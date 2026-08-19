import asyncio
import aiohttp
import aiofiles
import os
from typing import List, Optional, Dict, Tuple
from astrbot.api import logger
from datetime import datetime, timedelta, timezone


class DanbooruClient:
    def __init__(
        self,
        base_url: str = "https://danbooru.donmai.us",
        proxy: Optional[str] = None,
        save_dir: str = "./downloads",
        blocked_tags: Optional[List[str]] = None,
        max_concurrent_requests: int = 5,
        timeout: int = 20,
        max_retries: int = 3,
        user_id: int = 0,
    ):
        self.base_url = base_url.rstrip("/")
        self.proxy = proxy
        self.save_dir = save_dir
        self.blocked_tags = set(blocked_tags or [])
        self.timeout = timeout
        self.max_retries = max_retries

        self._semaphore = asyncio.Semaphore(max_concurrent_requests)
        self._last_request = 0
        self.user_id = user_id
        self.USER_AGENT = f"bot name: astrbot_plugin_danbooru_sub/1.0 (user #{self.user_id})"
        os.makedirs(self.save_dir, exist_ok=True)

    # ---------------------------
    # 内部工具
    # ---------------------------
    async def _image_obfus(self, img_data):
        """破坏图片哈希"""
        from PIL import Image as ImageP
        from io import BytesIO
        import random

        try:
            with BytesIO(img_data) as input_buffer:
                with ImageP.open(input_buffer) as img:
                    if img.mode != "RGB":
                        img = img.convert("RGB")

                    width, height = img.size
                    pixels = img.load()

                    points = []
                    for _ in range(3):
                        while True:
                            x = random.randint(0, width - 1)
                            y = random.randint(0, height - 1)
                            if (x, y) not in points:
                                points.append((x, y))
                                break

                    for x, y in points:
                        r, g, b = pixels[x, y]

                        r_change = random.choice([-1, 1])
                        g_change = random.choice([-1, 1])
                        b_change = random.choice([-1, 1])

                        new_r = max(0, min(255, r + r_change))
                        new_g = max(0, min(255, g + g_change))
                        new_b = max(0, min(255, b + b_change))

                        pixels[x, y] = (new_r, new_g, new_b)

                    with BytesIO() as output:
                        img.save(output, format="JPEG", quality=95, subsampling=0)
                        return output.getvalue()
        except Exception as e:
            logger.error(f"破坏图片哈希时发生错误: {str(e)}")
            return img_data

    async def _rate_limit(self):
        async with self._semaphore:
            now = asyncio.get_event_loop().time()
            delta = now - self._last_request
            if delta < 1:
                await asyncio.sleep(1 - delta)
            self._last_request = asyncio.get_event_loop().time()

    async def _request(
        self,
        session: aiohttp.ClientSession,
        url: str,
        params: Optional[Dict] = None,
    ):
        if self.user_id == 0:
            raise ValueError("User id is not set.")
        for attempt in range(1, self.max_retries + 1):
            try:
                await self._rate_limit()
                async with session.get(
                    url,
                    params=params,
                    proxy=self.proxy,
                    headers={"User-Agent": self.USER_AGENT},
                    timeout=aiohttp.ClientTimeout(total=self.timeout),
                ) as resp:
                    if resp.status == 200:
                        return await resp.json()
                    if resp.status >= 500:
                        raise aiohttp.ClientError(f"Server error {resp.status}")
                    raise aiohttp.ClientError(f"HTTP {resp.status}")
            except Exception as e:
                if attempt == self.max_retries:
                    logger.error(f"请求失败")
                    raise
                await asyncio.sleep(2**attempt)

    def _filter_blocked_tags(self, posts: List[Dict]) -> List[Dict]:
        if not self.blocked_tags:
            return posts
        result = []
        for post in posts:
            tags = set(post.get("tag_string", "").split())
            if not tags & self.blocked_tags:
                result.append(post)
        return result

    # ---------------------------
    # 1. 查询指定日期 & 数量的 popular post
    # ---------------------------

    async def get_popular_posts(
        self,
        date: str = "",
        page: int = 1,
    ) -> List[Dict]:
        """
        date: YYYY-MM-DD
        """
        url = f"{self.base_url}/explore/posts/popular.json"
        params = {"date": date, "scale": "day", "page": page}

        async with aiohttp.ClientSession() as session:
            posts = await self._request(session, url, params=params)
            return self._filter_blocked_tags(posts)

    # ---------------------------
    # 2. 获取指定作品信息
    # ---------------------------

    async def get_post(self, post_id: int) -> Dict:
        url = f"{self.base_url}/posts/{post_id}.json"
        async with aiohttp.ClientSession() as session:
            return await self._request(session, url)

    # ---------------------------
    # 3. 下载指定作品内容
    # ---------------------------

    async def download_post(self, post: Dict) -> Tuple[Optional[str], bool]:
        file_url = post.get("file_url")
        file_ext = post.get("file_ext")
        is_img = False
        if file_ext in ["png", "webp", "jpeg", "jpg"]:
            is_img = True
        else:
            file_url = post.get("preview_file_url")
        post_id = post.get("id")
        if not file_url:
            logger.error(f"作品{post_id}无可用图片链接")
            return None, is_img
        file_path = os.path.join(self.save_dir, f"{post_id}.jpg")
        if os.path.exists(file_path):
            return None, is_img
        if self.user_id == 0:
            return None, is_img

        async with aiohttp.ClientSession() as session:
            for attempt in range(1, self.max_retries + 1):
                try:
                    await self._rate_limit()
                    async with session.get(
                        file_url,
                        proxy=self.proxy,
                        headers={"User-Agent": self.USER_AGENT},
                        timeout=aiohttp.ClientTimeout(total=self.timeout),
                    ) as resp:
                        if resp.status != 200:
                            logger.error(
                                f"作品{post_id}下载失败,url:{resp.url},状态码:{resp.status}"
                            )
                            return None, is_img
                        img_data = await resp.read()
                        img_data = await self._image_obfus(img_data)
                        async with aiofiles.open(file_path, "wb") as f:
                            await f.write(img_data)

                        return file_path, is_img
                except Exception:
                    if attempt == self.max_retries:
                        logger.error(f"超过最大重试次数，下载失败")
                        return None, is_img
                    await asyncio.sleep(2**attempt)
        return None, is_img

    # ---------------------------
    # 4. 根据 tag 搜索
    # ---------------------------

    async def search_posts(
        self,
        tags: List[str],
    ) -> List[Dict]:
        """
        order: score | id | rank | random
        """
        url = f"{self.base_url}/posts.json"
        params = {"tags": " ".join(tags)}

        async with aiohttp.ClientSession() as session:
            posts = await self._request(session, url, params)
            return self._filter_blocked_tags(posts)

    # ---------------------------
    # 5. 下载昨日的 popular 作品
    # ---------------------------
    async def download_new_popular(
        self, target_count: int = 10, max_pages: int = 5
    ) -> List[Dict]:
        yesterday_utc = (datetime.now(timezone.utc) - timedelta(days=1)).strftime(
            "%Y-%m-%d"
        )
        new_posts = []
        # 只统计本地未缓存且下载成功的作品
        new_posts_count = 0
        for _page in range(1, max_pages + 1):
            popular_posts = await self.get_popular_posts(date=yesterday_utc, page=_page)
            for post in popular_posts:
                file_path, is_img = await self.download_post(post)
                if file_path:
                    new_posts.append(
                        {
                            "id": post.get("id"),
                            "source": post.get("source"),
                            "file_path": file_path,
                            "is_img": is_img,
                        }
                    )
                    new_posts_count += 1
                if new_posts_count >= target_count:
                    return new_posts
        logger.info(f"已到达最大查询页数，未下载足够多的新作品")
        return new_posts
