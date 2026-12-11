"""직접 만들기에 첨부한 문서(PDF, 한글 .hwp/.hwpx, 워드 .docx, .txt) → (본문 글, 안에 든 사진 bytes 목록).

한글(.hwp)은 별도 라이브러리 없이 읽는다: OLE 복합 문서에서 BodyText/Section* 을 풀어 문단 글자만 뽑는다.
"""
import io
import re
import struct
import zipfile
import zlib
from xml.etree import ElementTree as ET

MAX_IMAGES = 12


def extract(data, name):
    ext = (name.rsplit(".", 1)[-1] if "." in name else "").lower()
    try:
        if ext == "pdf" or data[:5] == b"%PDF-":
            return _pdf(data)
        if ext == "hwp" or data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
            return _hwp(data)
        if zipfile.is_zipfile(io.BytesIO(data)):
            return _zip(data)
        for enc in ("utf-8", "cp949", "utf-16"):
            try:
                return data.decode(enc), []
            except UnicodeDecodeError:
                pass
    except Exception as e:                     # 망가진 파일이라도 시안 만들기는 계속
        print(f"문서를 읽지 못함 {name}: {e}")
    return "", []


def _pdf(data):
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(data))
    text, imgs = [], []
    for page in r.pages[:30]:
        text.append(page.extract_text() or "")
        if len(imgs) < MAX_IMAGES:
            try:
                imgs += [im.data for im in page.images][: MAX_IMAGES - len(imgs)]
            except Exception:
                pass
    return "\n".join(text), imgs


def _zip(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    if "word/document.xml" in names:                                   # 워드
        parts = ["word/document.xml"]
        media = [n for n in names if n.startswith("word/media/")]
    else:                                                              # 한글 hwpx
        parts = sorted((n for n in names if re.match(r"Contents/section\d+\.xml$", n)),
                       key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[-1]).group()))
        media = [n for n in names if n.startswith("BinData/")]
    text = []
    for p in parts:
        root = ET.fromstring(z.read(p))
        for para in root.iter():
            if para.tag.rsplit("}", 1)[-1] != "p":
                continue
            line = "".join(t.text or "" for t in para.iter() if t.tag.rsplit("}", 1)[-1] == "t")
            if line.strip():
                text.append(line)
    # 문단 안에 문단이 들어간 표 같은 곳은 겹쳐 나올 수 있어 바로 앞과 같은 줄은 뺀다
    out = [l for i, l in enumerate(text) if i == 0 or l != text[i - 1]]
    return "\n".join(out), [z.read(n) for n in media[:MAX_IMAGES]]


# ── 한글 .hwp (HWP 5.0, OLE 복합 문서) ──
def _cfb(data):
    """OLE 복합 문서 → {경로: bytes}."""
    h = data[:512]
    ssz = 1 << struct.unpack_from("<H", h, 30)[0]
    mssz = 1 << struct.unpack_from("<H", h, 32)[0]
    n_fat, dir_start, mini_cut, mini_fat_start, n_mini, difat_start, n_difat = struct.unpack_from("<I I 4x I I I I I", h, 44)
    sec = lambda i: data[512 + i * ssz: 512 + (i + 1) * ssz]
    difat = list(struct.unpack_from("<109I", h, 76))
    d = difat_start
    for _ in range(n_difat):
        s = sec(d)
        difat += struct.unpack_from(f"<{ssz // 4 - 1}I", s)
        d = struct.unpack_from("<I", s, ssz - 4)[0]
    fat = []
    for i in difat[:n_fat]:
        fat += struct.unpack(f"<{ssz // 4}I", sec(i))

    def chain(start):
        out, i, n = [], start, 0
        while i < 0xFFFFFFFA and n < len(fat) + 1:
            out.append(i); i = fat[i]; n += 1
        return out

    read = lambda start: b"".join(sec(i) for i in chain(start))
    dirs = read(dir_start)
    ents = []
    for k in range(len(dirs) // 128):
        e = dirs[k * 128:(k + 1) * 128]
        ln = struct.unpack_from("<H", e, 64)[0]
        name = e[:max(ln - 2, 0)].decode("utf-16-le", "ignore")
        typ = e[66]
        left, right, child, start = struct.unpack_from("<III", e, 68) + struct.unpack_from("<I", e, 116)
        size = struct.unpack_from("<I", e, 120)[0]
        ents.append((name, typ, left, right, child, start, size))
    root = ents[0]
    mini_stream = read(root[5]) if root[5] < 0xFFFFFFFA else b""
    mfat = []
    if n_mini:
        raw = read(mini_fat_start)
        mfat = list(struct.unpack(f"<{len(raw) // 4}I", raw))

    def mread(start, size):
        out, i, n = [], start, 0
        while i < 0xFFFFFFFA and n < len(mfat) + 1:
            out.append(mini_stream[i * mssz:(i + 1) * mssz]); i = mfat[i]; n += 1
        return b"".join(out)[:size]

    files = {}

    def walk(idx, prefix, seen):
        if idx >= len(ents) or idx in seen:
            return
        seen.add(idx)
        name, typ, left, right, child, start, size = ents[idx]
        walk(left, prefix, seen); walk(right, prefix, seen)
        path = prefix + name
        if typ == 2:
            files[path] = mread(start, size) if size < mini_cut else read(start)[:size]
        elif typ == 1:
            walk(child, path + "/", seen)

    walk(root[4], "", set())
    return files


def _hwp(data):
    f = _cfb(data)
    flags = struct.unpack_from("<I", f.get("FileHeader", b"\0" * 40), 36)[0]
    if flags & 2:
        raise ValueError("암호가 걸린 한글 파일")
    unz = (lambda b: zlib.decompress(b, -15)) if flags & 1 else (lambda b: b)
    secs = sorted((k for k in f if re.match(r"BodyText/Section\d+$", k)), key=lambda k: int(k[16:]))
    lines = []
    for k in secs:
        b = unz(f[k])
        i = 0
        while i + 4 <= len(b):
            hdr = struct.unpack_from("<I", b, i)[0]
            tag, size = hdr & 0x3FF, hdr >> 20
            i += 4
            if size == 0xFFF:
                size = struct.unpack_from("<I", b, i)[0]; i += 4
            if tag == 67:                                   # HWPTAG_PARA_TEXT
                lines.append(_para(b[i:i + size]).strip())
            i += size
    imgs = []
    for k, v in f.items():
        if k.startswith("BinData/") and len(imgs) < MAX_IMAGES:
            try:
                imgs.append(unz(v))
            except zlib.error:
                imgs.append(v)
    return "\n".join(l for l in lines if l.strip()), imgs


def _para(b):
    out, i = [], 0
    n = len(b) // 2
    while i < n:
        c = struct.unpack_from("<H", b, i * 2)[0]
        if c < 32:
            if c in (10, 13):
                out.append("\n")
            elif c == 9:
                out.append("\t")
            # 0~31 중 확장/인라인 제어 문자는 8글자(16바이트)짜리
            if c in (1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23):
                i += 8
                continue
            i += 1
            continue
        out.append(chr(c))
        i += 1
    return "".join(out)
