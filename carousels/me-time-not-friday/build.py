# Builds index.html from template.html: embeds the comment screenshot,
# and embeds any font files placed in fonts/ (e.g. Aran, RinatZigdon).
import base64, pathlib, sys
here = pathlib.Path(__file__).parent
s = (here/'template.html').read_text()
img = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else here/'comment.jpg').read_bytes()
s = s.replace('__IMG__', 'data:image/jpeg;base64,' + base64.b64encode(img).decode())
faces = []
fmt = {'.ttf': 'truetype', '.otf': 'opentype', '.woff': 'woff', '.woff2': 'woff2'}
mime = {'.ttf': 'font/ttf', '.otf': 'font/otf', '.woff': 'font/woff', '.woff2': 'font/woff2'}
for f in sorted((here/'fonts').glob('*')) if (here/'fonts').exists() else []:
    if f.suffix not in fmt: continue
    family, _, weight = f.stem.partition('-')   # e.g. Aran-400.woff2
    data = base64.b64encode(f.read_bytes()).decode()
    faces.append(f"@font-face{{font-family:'{family}';src:url(data:{mime[f.suffix]};base64,{data}) format('{fmt[f.suffix]}');font-weight:{weight or 400};font-display:block}}")
s = s.replace('<!--__FONTFACE__-->', '<style>' + ''.join(faces) + '</style>' if faces else '')
(here/'index.html').write_text(s)
print('fonts embedded:', len(faces))
