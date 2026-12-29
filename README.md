# Side Alley（小巷）汉化项目

## 游戏信息
- 原名：Side Alley
- 中文名：小巷（暂译）
- 开发商：Nimavoha Interactive（开发与发行）
- 发行平台：Steam（Windows，AppID 3085660），2025-10-21 发售
- 引擎：Unity 6000.2.9f1，Mono
- 原语言：英语（界面、字幕）

- 本机 Steam Build ID：25168589

## 游戏简介

办公室职员戴夫接手一位据称精神崩溃的同事留下的办公桌，在抽屉里发现了恶魔学著作。他需要与同事交谈、调查都市里的线索，试着摆脱逐步逼近的诅咒。游戏结合恐怖视觉小说和第一人称点击探索，含心理恐怖与令人不安的画面。[Steam 官方商店](https://store.steampowered.com/app/3085660/Side_Alley/)

## 汉化目标
- 范围：剧情对白、交互选项、界面与可辨识的图片文字。
- 目标语言：简体中文
- 图片文字翻译：启用


## 对外发布

[下载小巷简体中文补丁 1.1](https://github.com/zfyu222/side-alley-hanhua/releases/) · [反馈问题](https://github.com/zfyu222/side-alley-hanhua/issues)

Side Alley_子非鱼汉化1.1.zip 适用于 Windows x64 Steam Build 25168589（保留历史 v1.0，支持直接覆盖升级）。安装、升级和恢复说明见发布页。补丁覆盖 2,996 处托管文本、804 个场景字段及 42 张图片。部分图片保留原文，旧存档可能保留当前节点的文字快照。

## 开发文件

- [正文译文](side-alley_text_translated.csv) 与 [托管指令和场景映射](side-alley_text.mapping.json) 按行对应。托管地址采用方法令牌和 IL 偏移，场景地址采用对象 ID 和字段名。
- [图片译文](side-alley_images_text_translated.csv) 通过 [图片映射](side-alley_images_text.mapping.json) 的 csv_row 对应图片区域。[排版参数](ImageText/overlay-styles.json) 用于叠字，[老板便条](scripts/render_boss_note.py) 单独清字重绘。
- [场景写入](scripts/patch_scene.py) 检查无损序列化，调整共用姓名控件位置，并合并垃圾桶罗伯特双层交错便条与行距。[字体支持](scripts/FontSupport/FontSupport.cs) 为 TextMeshPro 提供静态常规体（`wght=400`）Noto Sans SC 4096×4096 单图集回退，校正负 `_FaceDilate` / 高 `_OutlineSoftness` 回退材质、补偿强负行距并防止对话逐字打印协程抢写。[原件校验值](original_text_files.json) 用于识别版本。

## 验证和构建

独立运行 Python 3.12 的 `python verify.py` 检查两份单列译文的行数和映射覆盖。使用完整 StaticHanHua 工作区时，将仓库置于 Projects/side-alley，在此目录创建 Game 目录联接到正版游戏根目录。需要 .NET 8 SDK、Python 3.12、UnityPy 1.25.4、Pillow、fontTools、Tools 下的 dnSpy-net-win64、XUnity.AutoTranslator/libs、Fonts/NotoSC/NotoSansSC-variable.ttf、localization 和 image_text。

1. 使用 [ManagedText](scripts/ManagedText/Program.cs) 提取托管记录到 Analysis/managed.json，运行 `python scripts/extract_scene.py` 和 `python scripts/export_text.py` 重建正文原文。使用 [贴图导出](scripts/export_textures.py) 及图片映射定位原图。
2. 在工作区重新完成原文和译文校验，生成 TranslateFiles/reports/final_validation.json 及图片合入目录。原版游戏、源文、工作区共用工具、审校数据库和经过验收的图片中间文件不随仓库提供，单独克隆无法完整重建发布包。
3. 从原版运行 [构建入口](scripts/build_patch.py) `python scripts/build_patch.py --out Build/fresh --image-patch ImagePatch/verified-final`（图片目录需换成实际验收目录），或使用增量脚本 [update_font.py](scripts/update_font.py)、[update_robert_notes.py](scripts/update_robert_notes.py)、[update_dialogue_and_notes.py](scripts/update_dialogue_and_notes.py)。用 [安装工具](scripts/install_patch.py) `python scripts/install_patch.py --payload Build/fresh` 核对并安装，追加 `--restore` 恢复。发布时 [打包脚本](Dispatch/package.py) 读取本版 Build/dialogue-and-notes 和工作区发布工具。
