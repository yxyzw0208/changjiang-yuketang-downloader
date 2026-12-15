# 雨课堂课件下载器

一个运行在 Windows 本机的课件归档工具：登录长江雨课堂后，选择课程与课堂，把课堂里的幻灯片逐页下载，并合并成可直接打开的 PDF。

## 已实现

- 登录态持久化：正常运行时使用无头浏览器；需要登录时弹出受控浏览器窗口，扫码成功后自动切回无头。
- “我听的课 / 我教的课”课程列表与搜索。
- 按课程加载课堂列表，显示日期、结束状态和签到状态。
- 下载前预览课堂内的课件名称与页数。
- 多选课堂、批量下载、显示进度。
- 每个课堂下载全部课件；每份课件保留逐页 JPEG，同时合并成一份 PDF。
- 重复下载自动跳过已有图片；PDF 缺失时重新生成。
- 任务失败时显示原因，可一键重试；完成后可打开 PDF 或下载目录。
- 全部请求通过本地 Chromium Profile 发出，不保存账号密码。

## 运行方式

### 方式一：单文件程序（推荐）

从 [v0.1.0 Release](https://github.com/yxyzw0208/changjiang-yuketang-downloader/releases/tag/v0.1.0) 下载附件（当前 GitHub 显示的附件名为 `default.exe`，下载后可重命名为 `雨课堂课件下载器.exe`）。

如果目录里已经有打包好的单文件程序，直接双击：

```text
雨课堂课件下载器.exe
```

无需 Python，无需 bat 脚本。点击后会自动打开本地界面；首次运行或登录过期时弹出扫码窗口，登录成功后登录窗口自动关闭。程序数据保存在 exe 同一目录的 `data/` 和 `downloads/` 中。仓库不直接提交这个约 77 MB 的二进制文件，可按“构建单文件程序”一节生成。

### 方式二：从源码运行

需要 Python 3.12 和本机已安装的 Chrome 或 Edge。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

然后在 PowerShell 中运行：

```powershell
.\.venv\Scripts\python.exe run.py
```

也可以双击 `run.bat`；bat 只是源码启动的一种快捷方式，不是必需的。

启动后会自动打开本地界面：

```text
http://127.0.0.1:8765
```

使用扫码登录时，在浏览器窗口中用微信或雨课堂 App 完成即可。请保持程序窗口运行，关闭窗口即退出程序。

## 使用步骤

1. 登录，等待右上角显示“已登录”。
2. 在左侧选择“我听的课”或“我教的课”，点击一门课程。
3. 右侧出现该课程的课堂列表，按时间倒序。
4. 可点击“查看课件”确认该课堂包含哪些课件、各多少页。
5. 勾选一个或多个课堂，点击“下载所选课件”。
6. 在“下载任务”中查看进度；完成后点击“打开 PDF”或“打开目录”。

## 下载结果

```text
downloads/
  <课程名>/
    <YYYY-MM-DD>_<课堂标题>/
      <课堂标题>.pdf
      manifest.json
      01_<课件标题>/
        slide_001.jpg
        slide_002.jpg
        ...
      02_<课件标题>/
        ...
```

- PDF 由该课堂全部课件的幻灯片按课件顺序、页内顺序无损合并。
- `manifest.json` 记录课程、课堂、课件标题、每份课件的页数和生成时间。
- 已测通示例：一个包含 2 个课件的课堂共 148 页，生成 PDF 148 页。

## 项目结构

```text
app/
  browser.py         持久化 Chromium + 登录态切换 + 带 Cookie 请求
  adapter.py         长江雨课堂接口适配
  downloader.py      下载队列、并发控制、去重、PDF 合并、任务状态
  main.py            FastAPI 本地服务
  web/               本地界面（原生 HTML/CSS/JS，无外部依赖）
docs/
  platform-notes.md  已验证的平台接口与数据结构
tools/
  test_ui_e2e.py     本地界面端到端检查脚本
run.py / run.bat     源码启动入口
YutangDownloader.spec  PyInstaller 打包配置
requirements-build.txt 打包依赖
data/                浏览器 Profile、异常日志（不要分享）
downloads/           下载结果
```

## 依赖与环境

- Windows 10/11
- Python 3.12
- 本机已安装 Chrome 或 Edge（Playwright 通过 `channel` 启动）
- FastAPI + Uvicorn + Playwright（async）
- Pillow + img2pdf 用于 PDF 合并

## 构建单文件程序

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm YutangDownloader.spec
```

产物为 `dist\YutangDownloader.exe`，可复制并重命名为 `雨课堂课件下载器.exe`。打包后的程序会在 exe 所在目录读写 `data/` 和 `downloads/`。

## 验证

已手工/脚本验证：

- 登录态复用与重新打开登录窗口 → 自动切回无头模式；
- “我听的课 / 我教的课”课程列表；
- 课堂列表与课件预览；
- 下载 148 页，PDF 页数 148，页面尺寸正确；
- 同一课堂重复下载会跳过已有文件；
- 本地界面无控制台错误；
- 单文件 exe 在隔离目录中完成登录态读取、148 页下载并生成 148 页 PDF。

登录态和下载结果分别保存在本地 `data/`、`downloads/` 目录，均已写入 `.gitignore`，不会进入仓库。

## 范围说明

当前版本聚焦“课堂回顾”的幻灯片课件，不处理视频回放、课程资料附件、讨论区、测验和成绩单。平台接口若发生变更，平台相关逻辑集中在 `app/adapter.py`，按 `docs/platform-notes.md` 重新对照即可。
