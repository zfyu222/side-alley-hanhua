import sys,json,subprocess
from pathlib import Path
d='Build/dialogue-and-notes/'
a=[sys.executable,'-X','utf8','../../.agents/skills/game-release-patch/scripts/create_release_patch.py','--project','.','--game-name','Side Alley','--chinese-name','小巷','--english-name','Side Alley','--introduction','《小巷》是一款结合第一人称点击探索的心理恐怖视觉小说。戴夫接手同事的办公桌，在抽屉里翻出了一本恶魔学著作。你将扮演戴夫，在办公室和街巷间搜寻线索，与同事交谈，寻找摆脱诅咒的办法。','--coverage','剧情对白、交互选项、界面文字，以及便条、档案、书封和场景标识等 42 张图片。','--game-version','Steam Build 25168589','--platform','Windows x64','--install','解压到 Side Alley.exe 所在文件夹，双击“安装汉化.cmd”，然后从 Steam 启动游戏。','--upgrade','将新版解压到同一文件夹并覆盖，双击“安装汉化.cmd”。','--uninstall','双击“卸载汉化.cmd”。','--steam-url','https://store.steampowered.com/app/3085660/','--installer-config','Dispatch/installer.json','--installer-auxiliary','Dispatch/OFL.txt=汉化工具/NotoSansSC-OFL.txt','--changes','修复公告栏值班表和出租公告字色过浅、放大后文字消失，以及标题和备忘录上下行重叠的问题；修复垃圾桶罗伯特手写便条双层重字和残缺英文；修复对话框偶现逐字闪烁问题。']
for k,v in json.loads(Path('Dispatch/release_links.json').read_text(encoding='utf8')).items():
 if k!='launch_mode':a+=['--'+k.replace('_','-'),v]
for f in json.loads(Path(d+'text_build.json').read_text())['files']:a+=['--include',d+f['path']+'='+f['path']]
subprocess.run(a+sys.argv[1:],check=True)
