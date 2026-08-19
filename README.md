# AstrBot danbooru_sub 插件

一个用于订阅danbooru作品更新的AstrBot插件，定时下载流行作品并推送到群聊。
请合理设置刷新间隔和最大查询页数，避免浪费网站资源。如果有条件，请多多支持danbooru的更新。

## 🛠️ 安装步骤

1. **克隆插件到AstrBot插件目录**
```bash
cd /path/to/astrbot/plugins
git clone https://github.com/Joker42S/astrbot_plugin_danbooru_sub.git
```

2. **重启AstrBot**
 
3. **配置参数**
   - 配置网站地址，默认为danbooru域名，也支持同架构的aibooru
   - 配置danbooru账号的ID，用于合法访问danbooru的API获取资源
   - 如有必要，配置代理服务器
   - 设置每次更新作品数等参数（请参考danbooru最新的API使用规范设置合理数值）


## 📖 使用方法

```bash
# 在群聊中发送，为该群聊订阅更新
/订阅danbooru

# 立即检查并推送一次更新
/刷新danbooru

## 📄 许可证

本项目遵循开源许可证，具体许可证信息请查看项目根目录下的 LICENSE 文件。
