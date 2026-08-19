from typing import List, Dict

from astrbot.api.event import filter, AstrMessageEvent, MessageChain
from astrbot.api.star import Context, Star, register, StarTools
from astrbot.api import logger
from astrbot.api.event import MessageChain
from astrbot.api.message_components import File

import asyncio
from .danbooru import DanbooruClient
from pathlib import Path
import json
import img2pdf
from datetime import datetime


class DanbooruSub(Star):
    def __init__(self, context: Context, config: dict):
        super().__init__(context)
        self.config = config
        self.context = context

    async def initialize(self):
        self.plugin_name = "danbooru_sub"
        self.check_interval = self.config.get("check_interval", 420)
        self.max_page = self.config.get("max_page", 5)
        self.target_count = self.config.get("target_count", 10)
        self.base_url = self.config.get("base_url", None)
        self.safe_base_url = self.config.get("safe_base_url", None)
        self.base_dir = StarTools.get_data_dir(self.plugin_name)
        self.temp_dir = self.base_dir / "temp"
        if not self.temp_dir.exists():
            self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.sub_sources_file: Path = self.base_dir / "sub_sources.json"
        self.blocked_tags = self.config.get("blocked_tags", [])
        self.proxy = self.config.get("proxy", "")
        self.user_id = self.config.get("user_id", 0)
        self.danbooru = (
            DanbooruClient(
                base_url=self.base_url,
                blocked_tags=self.blocked_tags,
                proxy=self.proxy,
                user_id=self.user_id,
                save_dir=str(self.temp_dir),
            )
            if self.base_url and self.base_url != ''
            else None
        )
        self.safebooru = (
            DanbooruClient(
                base_url=self.safe_base_url,
                blocked_tags=self.blocked_tags,
                proxy=self.proxy,
                save_dir=str(self.temp_dir),
            )
            if self.safe_base_url and self.safe_base_url != ''
            else None
        )
        self.sub_check_task = asyncio.create_task(self.start())
        self.send_url = self.config.get("send_url", False)

    async def start(self):
        while True:
            await asyncio.sleep(self.check_interval * 60)
            await self._refresh_sub()

    @filter.command("订阅danbooru")
    async def add_sub(self, event: AstrMessageEvent):
        new_source = event.unified_msg_origin
        sources = self._load_sub_sources()
        if new_source in sources:
            yield event.plain_result("已订阅，无需重复订阅")
            return
        sources.append(new_source)
        await self._save_sub_sources(sources)
        yield event.plain_result("订阅成功")

    @filter.command("刷新danbooru")
    async def refresh_sub(self, event: AstrMessageEvent):
        if self.user_id == 0:
            yield event.plain_result("无有效的danbooru账号ID，请管理员前往配置中填写。")
            return
        await self._refresh_sub()
        yield event.plain_result("刷新完成")

    async def _refresh_sub(self):
        if self.user_id == 0:
            logger.error("无有效的danbooru账号ID，请管理员前往配置中填写。")
            return
        sources = self._load_sub_sources()
        if not sources or len(sources) == 0:
            logger.info("无订阅源，无需刷新")
            return
        if self.danbooru:
            await self._send_danbooru_update(self.danbooru, sources, 'danbooru', use_pdf=True)
        if self.safebooru:
            await self._send_danbooru_update(self.safebooru, sources, 'safebooru', use_pdf=False)

    async def _send_danbooru_update(
        self, danbooru_client: DanbooruClient, subscription_sources, title, use_pdf=False
    ):
        if not danbooru_client or not subscription_sources:
            return
        new_articles: List[Dict] = await danbooru_client.download_new_popular(
            self.target_count, self.max_page
        )
        if len(new_articles) > 0:
            msg = MessageChain().message(
                f"即将发送{len(new_articles)}个{title}流行作品。\n"
            )
            for source in subscription_sources:
                await self.context.send_message(source, msg)
        if use_pdf:
            text = "作品信息\n"
            img_paths = []
            index = 0
            for article in new_articles:
                index += 1
                source_info = ""
                if self.send_url:
                    source_info = (
                        f"【{index}】【{title}作品链接】："
                        + danbooru_client.base_url
                        + f'/posts/{article.get("id")}'
                    )
                else:
                    source_info = f"【{index}】【{title}作品id】：{article.get('id')}"
                # source = article.get("source", "无")
                text = text + source_info + "\n"
                if not article.get('is_img'):
                    text += "【作品包含视频/动图，仅展示预览图】\n"
                file_path = article.get("file_path", "")
                if file_path!= '':
                    img_paths.append(file_path)

            file_name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
            pdf_path = self.temp_dir / file_name
            with open(pdf_path, "wb") as f:
                f.write(img2pdf.convert(img_paths))
            msg = MessageChain().message(text)
            msg.chain.append(File(file=str(pdf_path), name=file_name))
            for source in subscription_sources:
                    try:
                        await self.context.send_message(source, msg)
                    except Exception as e:
                        logger.error(f"发送消息到{source}时失败：{e}")
        else:
            for article in new_articles:
                source_info = ""
                if self.send_url:
                    source_info = (
                        "【{title}作品链接】："
                        + danbooru_client.base_url
                        + f'/posts/{article.get("id")}'
                    )
                else:
                    source_info = f"【{title}作品id】：{article.get('id')}"
                # source = article.get("source", "无")
                file_path = article.get("file_path", "")
                msg = MessageChain().message(
                    f"""{source_info}
{'' if article.get('is_img') else '【作品包含视频/动图，以下为预览图】'}"""
                )
                img_msg = MessageChain().file_image(file_path)
                for source in subscription_sources:
                    try:
                        await self.context.send_message(source, msg)
                        await self.context.send_message(source, img_msg)
                    except Exception as e:
                        logger.error(f"发送消息到{source}时失败：{e}")

    def _load_sub_sources(self):
        if not Path.exists(self.sub_sources_file):
            return []
        with open(str(self.sub_sources_file), "r", encoding="utf-8") as f:
            return json.load(f)

    async def _save_sub_sources(self, sources):
        with open(str(self.sub_sources_file), "w", encoding="utf-8") as f:
            json.dump(sources, f, ensure_ascii=False, indent=4)

    async def terminate(self):
        if self.sub_check_task and not self.sub_check_task.done():
            self.sub_check_task.cancel()
            try:
                await self.sub_check_task
            except asyncio.CancelledError:
                logger.info(
                    "danbooru sub task was successfully cancelled during terminate."
                )
            except Exception as e:
                logger.error(f"Error awaiting cancellation of danbooru sub task: {e}")
