import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(ROOT, 'assets')
os.makedirs(ASSETS, exist_ok=True)


def make_icon():
    from PIL import Image, ImageDraw
    img = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, 248, 248], radius=52, fill=(28, 31, 38, 255), outline=(68, 74, 90, 255), width=4)
    bars = [
        (44, 128, 86, 204, (63, 185, 80, 255)),
        (106, 88, 148, 204, (230, 170, 40, 255)),
        (168, 46, 210, 204, (76, 141, 255, 255)),
    ]
    for x0, y0, x1, y1, col in bars:
        d.rounded_rectangle([x0, y0, x1, y1], radius=10, fill=col)
    d.line([(44, 108), (126, 64), (188, 32)], fill=(236, 236, 240, 255), width=10)
    p = os.path.join(ASSETS, 'app.ico')
    img.save(p, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return p


def main():
    icon = make_icon()
    cmd = [
        sys.executable, '-m', 'PyInstaller',
        '--noconfirm', '--clean',
        '--onefile', '--noconsole',
        '--name', 'LLMQuotaMeter',
        '--icon', icon,
        '--distpath', os.path.join(ROOT, 'dist'),
        '--workpath', os.path.join(ROOT, 'build'),
        '--specpath', ROOT,
        '--hidden-import', 'win32timezone',
        '--exclude-module', 'numpy',
        '--exclude-module', 'pandas',
        '--exclude-module', 'matplotlib',
        '--exclude-module', 'cryptography',
        '--exclude-module', 'openpyxl',
        os.path.join(ROOT, 'LLMQuotaMeter.pyw'),
    ]
    subprocess.run(cmd, cwd=ROOT, check=True)
    dist_exe = os.path.join(ROOT, 'dist', 'LLMQuotaMeter.exe')
    root_exe = os.path.join(ROOT, 'LLMQuotaMeter.exe')
    try:
        shutil.copy2(dist_exe, root_exe)
    except PermissionError:
        print('dist/LLMQuotaMeter.exe 已生成；根目录副本正被运行中的旧实例占用，请退出旧实例后手动复制。')
    work_dir = os.path.join(ROOT, 'build')
    if os.path.isdir(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    print('Built:', dist_exe, f'({os.path.getsize(dist_exe) / 1024 / 1024:.1f} MB)')
    print('Copied to:', root_exe)


if __name__ == '__main__':
    main()
