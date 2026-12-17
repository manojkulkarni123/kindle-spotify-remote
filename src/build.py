"""Puts the files in this folder together into ../kindle.py, so people only have to download one file.
Run it after changing anything here: python src/build.py"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
KINDLE_FILES = ("music.py", "kindle_opts.py", "screens.py", "screen_focus.py", "run.py", "dash.sh", "2-kindle-dash.lua")
MARK = "FILES = {}  # build.py puts the files from src/ in here\n"


def read(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


block = "FILES = {\n"
for name in KINDLE_FILES:
    text = read(name)
    assert "'''" not in text, f"{name} must not contain three single quotes"
    block += f"    {name!r}: r'''{text}''',\n"
block += "}\n"

code = read("laptop_tool.py")
assert code.count(MARK) == 1
code = code.replace(MARK, block)
compile(code, "kindle.py", "exec")
with open(os.path.join(HERE, "..", "kindle.py"), "w", encoding="utf-8", newline="\n") as f:
    f.write(code)
print("built kindle.py")
