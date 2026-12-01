# 车企 OTA 功能查询

采集汽车之家「车辆 OTA 资讯」专题，每篇报道保留日期、原文链接和标题，并从正文按动作词提取功能线索。网页支持关键词、品牌、功能域和报道日期筛选，CSV 导出当前筛选结果。

## 本地运行

需要 Python 3.10+、Pillow、Tesseract 及 chi_sim、eng 语言包。Ubuntu 可运行 `sudo apt-get install tesseract-ocr tesseract-ocr-chi-sim tesseract-ocr-eng`，再运行 `python -m pip install Pillow`。

```sh
python -m src.ota_monitor
python -m http.server 8000 --directory docs
```

浏览器打开 http://localhost:8000 。默认扫描近 90 天的列表并保留已积累的历史数据。可用 `--days 7` 缩小扫描窗口。文章以规范化链接去重，已提取功能的报道不会重复入库，未提取到功能的报道会在扫描窗口内重试。若报道后来修改，已成功收录的内容不会自动重采。

## 自动更新

`Update OTA monitor` 每周三北京时间 09:15 计划运行，写回 `docs/updates.json`。GitHub Pages 的发布来源选 main 分支的 /docs 目录即可展示网页。网页采集也支持手动运行。旧的飞书推送任务仅手动运行，历史记录独立保存。

## 数据口径

日期表示报道发表日期。品牌和版本从标题识别，功能域取自 `config/taxonomy.json`。规则按原文动作词及列举项拆分，可能漏项、拆分不准或将同义描述分别收录。未解析到功能的报道标为待复核。统计行数表示功能线索条数，并非厂商正式发布的功能总数。

具体更新内容只收录对应标题下的配图原文，保留换行。OCR 自动匹配海报标题与相邻说明，人工核对的配图转录优先。暂无匹配时显示「暂无配图说明」。
