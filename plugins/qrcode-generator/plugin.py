# -*- coding: utf-8 -*-
"""二维码生成插件：零依赖纯算法实现 QR 编码，生成可扫的 SVG。

实现范围：字节模式（UTF-8）、纠错等级 M、版本 1-10（最多约 213 字节），
含 Reed-Solomon 纠错码、8 种掩码按罚分规则选优、格式/版本信息 BCH 编码。
不依赖任何第三方库，离线可用。
"""

TOOLS = [{
    "name": "qrcode_generate",
    "description": "把文本或链接生成二维码 SVG（零依赖、离线可用，最多约 213 字节）",
    "parameters": {"type": "object",
                   "properties": {"text": {"type": "string"},
                                  "size": {"type": "number"}},
                   "required": ["text"]},
}]

# 纠错等级 M：每块纠错码字数 / 纠错块数（版本 1-10）
_ECC_PER_BLOCK = [0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26]
_NUM_BLOCKS = [0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5]
_ALIGN_CENTERS = {2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
                  6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
                  9: [6, 26, 46], 10: [6, 28, 50]}
_REMAINDER_BITS = [0, 7, 7, 7, 7, 7, 0, 0, 0, 0]  # 版本 1-10


def _gf_tables():
    exp = [0] * 512
    log = [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


_EXP, _LOG = _gf_tables()


def _gf_mul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(len(result)):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < len(result):
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _raw_data_modules(ver):
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        num_align = ver // 7 + 2
        result -= (25 * num_align - 10) * num_align - 55
        if ver >= 7:
            result -= 36
    return result


def _data_capacity_bits(ver):
    total_codewords = _raw_data_modules(ver) // 8
    return (total_codewords - _ECC_PER_BLOCK[ver] * _NUM_BLOCKS[ver]) * 8


def _append_bits(bits, value, length):
    for i in range(length - 1, -1, -1):
        bits.append((value >> i) & 1)


def _encode_codewords(data, ver):
    bits = []
    _append_bits(bits, 0b0100, 4)  # 字节模式
    _append_bits(bits, len(data), 8 if ver <= 9 else 16)
    for byte in data:
        _append_bits(bits, byte, 8)
    capacity = _data_capacity_bits(ver)
    _append_bits(bits, 0, min(4, capacity - len(bits)))  # 终止符
    while len(bits) % 8:
        bits.append(0)
    pad = 0xEC
    while len(bits) < capacity:
        _append_bits(bits, pad, 8)
        pad ^= 0xEC ^ 0x11
    codewords = []
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits[i:i + 8]:
            byte = (byte << 1) | bit
        codewords.append(byte)
    # 分块、算纠错、交织
    num_blocks = _NUM_BLOCKS[ver]
    ecc_len = _ECC_PER_BLOCK[ver]
    total = _raw_data_modules(ver) // 8
    num_short = num_blocks - total % num_blocks
    short_len = total // num_blocks
    divisor = _rs_divisor(ecc_len)
    blocks, pos = [], 0
    for i in range(num_blocks):
        data_len = short_len - ecc_len + (0 if i < num_short else 1)
        block_data = codewords[pos:pos + data_len]
        pos += data_len
        blocks.append((block_data, _rs_remainder(block_data, divisor)))
    result = []
    for i in range(max(len(b[0]) for b in blocks)):
        for block_data, _ in blocks:
            if i < len(block_data):
                result.append(block_data[i])
    for i in range(ecc_len):
        for _, ecc in blocks:
            result.append(ecc[i])
    return result


def _format_bits(mask):
    data = (0b00 << 3) | mask  # 纠错等级 M 的格式位为 00
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(ver):
    rem = ver
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return (ver << 12) | rem


def _mask_bit(mask, x, y):
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (y // 2 + x // 3) % 2 == 0
    if mask == 5:
        return (x * y) % 2 + (x * y) % 3 == 0
    if mask == 6:
        return ((x * y) % 2 + (x * y) % 3) % 2 == 0
    return ((x + y) % 2 + (x * y) % 3) % 2 == 0


class _Matrix:
    def __init__(self, ver):
        self.ver = ver
        self.size = ver * 4 + 17
        self.modules = [[False] * self.size for _ in range(self.size)]
        self.function = [[False] * self.size for _ in range(self.size)]

    def set_function(self, x, y, dark):
        if 0 <= x < self.size and 0 <= y < self.size:
            self.modules[y][x] = dark
            self.function[y][x] = True

    def draw_function_patterns(self):
        size = self.size
        for i in range(size):  # 时序图案
            self.set_function(6, i, i % 2 == 0)
            self.set_function(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):  # 定位图案
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    dist = max(abs(dx), abs(dy))
                    self.set_function(cx + dx, cy + dy,
                                      dist != 2 and dist != 4)
        centers = _ALIGN_CENTERS.get(self.ver, [])
        for cy in centers:  # 对齐图案
            for cx in centers:
                if (cx, cy) in ((centers[0], centers[0]),
                                (centers[0], centers[-1]),
                                (centers[-1], centers[0])):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set_function(cx + dx, cy + dy,
                                          max(abs(dx), abs(dy)) != 1)
        self.draw_format_bits(0)  # 先占位，选好掩码后重画
        if self.ver >= 7:  # 版本信息
            bits = _version_bits(self.ver)
            for i in range(18):
                bit = ((bits >> i) & 1) == 1
                self.set_function(size - 11 + i % 3, i // 3, bit)
                self.set_function(i // 3, size - 11 + i % 3, bit)

    def draw_format_bits(self, mask):
        size = self.size
        bits = _format_bits(mask)
        for i in range(6):
            self.set_function(8, i, ((bits >> i) & 1) == 1)
        self.set_function(8, 7, ((bits >> 6) & 1) == 1)
        self.set_function(8, 8, ((bits >> 7) & 1) == 1)
        self.set_function(7, 8, ((bits >> 8) & 1) == 1)
        for i in range(9, 15):
            self.set_function(14 - i, 8, ((bits >> i) & 1) == 1)
        for i in range(8):
            self.set_function(size - 1 - i, 8, ((bits >> i) & 1) == 1)
        for i in range(8, 15):
            self.set_function(8, size - 15 + i, ((bits >> i) & 1) == 1)
        self.set_function(8, size - 8, True)  # 固定黑模块

    def place_data(self, codewords):
        bits = []
        for byte in codewords:
            _append_bits(bits, byte, 8)
        bits.extend([0] * _REMAINDER_BITS[self.ver - 1])
        i = 0
        right = self.size - 1
        while right >= 1:
            if right == 6:
                right = 5
            upward = ((right + 1) & 2) == 0
            for vert in range(self.size):
                y = self.size - 1 - vert if upward else vert
                for x in (right, right - 1):
                    if not self.function[y][x]:
                        self.modules[y][x] = i < len(bits) and bits[i] == 1
                        i += 1
            right -= 2

    def masked_copy(self, mask):
        rows = [row[:] for row in self.modules]
        for y in range(self.size):
            for x in range(self.size):
                if not self.function[y][x] and _mask_bit(mask, x, y):
                    rows[y][x] = not rows[y][x]
        # 在副本上重画格式信息
        saved = self.modules
        self.modules = rows
        self.draw_format_bits(mask)
        rows = self.modules
        self.modules = saved
        return rows


def _penalty(rows):
    size = len(rows)
    score = 0
    lines = rows + [[rows[y][x] for y in range(size)] for x in range(size)]
    for line in lines:
        run_color, run_len = line[0], 1
        for cell in line[1:]:
            if cell == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_color, run_len = cell, 1
        if run_len >= 5:
            score += 3 + (run_len - 5)
        text = "".join("1" if c else "0" for c in line)
        score += 40 * (text.count("00001011101") + text.count("10111010000"))
    for y in range(size - 1):
        for x in range(size - 1):
            if rows[y][x] == rows[y][x + 1] == rows[y + 1][x] == rows[y + 1][x + 1]:
                score += 3
    dark = sum(sum(row) for row in rows)
    total = size * size
    k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
    return score + k * 10


def _make_matrix(data):
    for ver in range(1, 11):
        header = 4 + (8 if ver <= 9 else 16)
        if header + len(data) * 8 <= _data_capacity_bits(ver):
            break
    else:
        return None, None
    matrix = _Matrix(ver)
    matrix.draw_function_patterns()
    matrix.place_data(_encode_codewords(data, ver))
    best = min(range(8), key=lambda m: _penalty(matrix.masked_copy(m)))
    return matrix.masked_copy(best), ver


def _to_svg(rows, size_px):
    margin = 4  # 静区，保证可扫
    dim = len(rows) + margin * 2
    parts = []
    for y, row in enumerate(rows):
        x = 0
        while x < len(row):
            if row[x]:
                start = x
                while x < len(row) and row[x]:
                    x += 1
                parts.append("M%d %dh%dv1h-%dz" % (
                    start + margin, y + margin, x - start, x - start))
            else:
                x += 1
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
            'viewBox="0 0 %d %d"><rect width="%d" height="%d" fill="#fff"/>'
            '<path d="%s" fill="#000"/></svg>'
            % (size_px, size_px, dim, dim, dim, dim, "".join(parts)))


def qrcode_generate(args, ctx):
    text = str(args.get("text") or "")
    if not text:
        return "请给我要生成二维码的文本或链接。"
    try:
        size_px = max(64, min(2048, int(args.get("size") or 256)))
    except (TypeError, ValueError):
        size_px = 256
    data = text.encode("utf-8")
    rows, ver = _make_matrix(data)
    if rows is None:
        return ("内容太长了：%d 字节，本插件最多支持约 213 字节"
                "（中文约 70 字）。请缩短内容，或改用短链接。" % len(data))
    svg = _to_svg(rows, size_px)
    return ("已生成二维码（版本 %d，纠错等级 M，%d×%d 模块，内容 %d 字节）。\n"
            "把下面 SVG 存成 .svg 文件即可用浏览器打开、打印或发给别人扫：\n"
            "```svg\n%s\n```" % (ver, len(rows), len(rows), len(data), svg))


def call_tool(name, args, ctx):
    if name == "qrcode_generate":
        return qrcode_generate(args, ctx)
    return "未知工具：%s" % name
