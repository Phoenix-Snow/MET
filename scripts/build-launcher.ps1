# 编译无控制台单文件启动器 exe（与主服务共用同一端口，不额外占用端口）
$ErrorActionPreference = 'Stop'
# 脚本位于 <项目根>\scripts；代码、依赖和构建缓存都在根目录的子文件夹中，
# 最终 exe 输出到项目根目录（根目录只保留 exe 与 README 两个文件）。
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw '未找到 .venv\Scripts\python.exe，请先运行 scripts\start.bat 初始化依赖'
}
& $python -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) {
    & $python -m pip install pyinstaller
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 安装失败' }
}
$icon = Join-Path $root 'backend\frontend\logo.ico'
if (-not (Test-Path $icon)) {
    & $python -c "from PIL import Image; im=Image.open(r'backend/frontend/logo.png').convert('RGBA'); im.thumbnail((512,512)); im.save(r'backend/frontend/logo.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
    if ($LASTEXITCODE -ne 0) { throw '生成图标失败' }
}
$entry = Join-Path $root 'backend\launcher.py'
# 构建中间产物统一放在 runtime/build 下，根目录不生成 build/、*.spec 等杂物
$work = Join-Path $root 'runtime\build\pyinstaller'
New-Item -ItemType Directory -Force -Path $work | Out-Null
# 工作区目录带低完整性标签（Low IL）：在项目目录内生成/复制的 exe 会继承 Low，
# 以低完整性运行将无法写入 runtime（中完整性）与 %TEMP%（启动主服务时报
# Permission denied）。因此先输出到同一磁盘的中完整性目录（项目上一级），再用
# Move-Item 移到项目根：同卷移动保留源文件的完整性标签，Copy-Item 会重新继承 Low。
$stage = Join-Path (Split-Path -Parent $root) '.met_launcher_build'
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force -Path $stage | Out-Null
# 解包临时目录放 LocalLow，低完整性环境下也能在 %TEMP% 之外创建 _MEI 目录。
& $python -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name '气象数智协作系统' --icon $icon `
    --hidden-import backend.integrity `
    --runtime-tmpdir '%USERPROFILE%\AppData\LocalLow\MetLauncher' `
    --distpath $stage --workpath $work --specpath $work $entry
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 编译失败' }
$built = Join-Path $stage '气象数智协作系统.exe'
$target = Join-Path $root '气象数智协作系统.exe'
if (-not (Test-Path $built)) { throw '未找到编译产物' }
Move-Item -Force $built $target
Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue
Write-Host ('已生成：' + $target)
