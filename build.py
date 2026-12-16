"""Rebuilds kindle.py and kindle_server.py from src/. Run it after changing anything in src/: python build.py

Each tool carries the Kindle's files inside itself, so people only have to download one file."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
KINDLE_FILES = ("kindle_opts.py", "screens.py", "screen_focus.py", "run.py", "dash.sh", "2-kindle-dash.lua")
MARK = "FILES = {}  # build.py puts the files from src/ in here\n"


def read(name):
    with open(os.path.join(HERE, "src", name), encoding="utf-8") as f:
        return f.read()


block = "FILES = {\n"
for name in KINDLE_FILES:
    text = read(name)
    assert "'''" not in text, f"{name} must not contain three single quotes"
    block += f"    {name!r}: r'''{text}''',\n"
block += "}\n"

for template, tool in (("laptop_tool.py", "kindle.py"), ("installer.py", "kindle_server.py")):
    code = read(template)
    assert code.count(MARK) == 1, template
    code = code.replace(MARK, block)
    compile(code, tool, "exec")
    with open(os.path.join(HERE, tool), "w", encoding="utf-8", newline="\n") as f:
        f.write(code)
    print("built", tool)
