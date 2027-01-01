"""Portable private archive values and bounded original-file envelopes."""
from __future__ import annotations

import re
import json
from pathlib import Path
import unicodedata
import zlib

# Explicit boundary sets keep the historical admission rules reproducible
# across the two runtimes, rather than relying on locale-sensitive trimming.
_PY_EDGE="\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"+''.join(chr(n) for n in range(0x2000,0x200b))+"\u2028\u2029\u202f\u205f\u3000"
_JS_EDGE="\t\n\v\f\r \xa0\u1680"+''.join(chr(n) for n in range(0x2000,0x200b))+"\u2028\u2029\u202f\u205f\u3000\ufeff"
_EDGE=_PY_EDGE+"\ufeff"
_OLD_CONTROL=re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]")
_NEW_CONTROL=re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff]")
_ONE_LINE=re.compile(r"[\t\n\u2028\u2029]")
_EXTENSIONS={".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",".webp":"image/webp",".pdf":"application/pdf"}


def canonical_text(value):
    return normalize_portable(value.replace("\r\n","\n").replace("\r","\n")).strip(_EDGE)


def spreadsheet_formula_risk(value):
    """Detect a spreadsheet formula prefix without modifying the original text."""
    return value.startswith(("\t","\r","\n")) or value.lstrip(_EDGE).startswith(("=","+","-","@"))


def historical_text(value,limit,multiline=False,required=False):
    return (isinstance(value,str) and len(value)<=limit and (not required or bool(value))
            and value==normalize_portable(value)
            and (value==value.strip(_PY_EDGE) or value==value.strip(_JS_EDGE))
            and not _OLD_CONTROL.search(value)
            and (multiline or not any(ch in value for ch in "\t\n")))


def canonical_text_valid(value,limit,multiline=False,required=False):
    return (isinstance(value,str) and len(value)<=limit and (not required or bool(value))
            and value==canonical_text(value)
            and not _NEW_CONTROL.search(value)
            and (multiline or not _ONE_LINE.search(value)))


def exact_text_required(value,multiline=False):
    # The caller has already validated the historical length and requiredness.
    if _contains_legacy_unknown(value):return True
    # There are no later-assigned boundaries, so native NFC is stable here.
    return (value!=unicodedata.normalize("NFC",value.replace("\r\n","\n").replace("\r","\n")).strip(_EDGE)
            or bool(_NEW_CONTROL.search(value)) or (not multiline and bool(_ONE_LINE.search(value))))


# Fixed Unicode 17.0 assigned non-C scalar ranges, with a Unicode 15.0
# baseline for detecting names that an older deployment could strip.
_FILENAME_RANGES=json.loads((Path(__file__).resolve().parents[1]/"web"/"portable-filename-ranges.json").read_text("utf-8"))


def _in_ranges(code,ranges):
    low=0;high=len(ranges)
    while low<high:
        mid=(low+high)//2;start,end=ranges[mid]
        if code<start:high=mid
        elif code>end:low=mid+1
        else:return True
    return False


def filename_character_allowed(ch):
    return _in_ranges(ord(ch),_FILENAME_RANGES["allowed"])


def _new_filename_character(ch):
    return _in_ranges(ord(ch),_FILENAME_RANGES["assigned_after_legacy"])


# A BMP-only compiled range class uses a compact character set in CPython.
# The separate astral scan uses a fixed-byte lookup rather than testing
# hundreds of intervals for every ordinary CJK code point.
_LEGACY_BMP=re.compile("["+''.join(chr(a)+("-"+chr(min(b,0xffff)) if a!=min(b,0xffff) else "")
    for a,b in _FILENAME_RANGES["legacy_unassigned"] if a<=0xffff)+"]")
_ASTRAL=re.compile("[\U00010000-\U0010ffff]")
_legacy_astral=bytearray(0x100000)
for _a,_b in _FILENAME_RANGES["legacy_unassigned"]:
    if _b>=0x10000:
        _start=max(_a,0x10000)-0x10000;_end=_b-0x10000+1
        _legacy_astral[_start:_end]=b"\x01"*(_end-_start)
_LEGACY_ASTRAL=bytes(_legacy_astral)
del _legacy_astral,_a,_b,_start,_end


def _contains_legacy_unknown(value):
    return bool(_LEGACY_BMP.search(value)) or any(_LEGACY_ASTRAL[ord(m.group())-0x10000] for m in _ASTRAL.finditer(value))


def normalize_portable(value):
    """Normalize runs of Unicode 15 assigned characters; retain later or
    unknown scalars as boundaries. The same rule works on newer runtimes."""
    if value.isascii():return value
    positions=[m.start() for m in _LEGACY_BMP.finditer(value)]
    positions.extend(m.start() for m in _ASTRAL.finditer(value) if _LEGACY_ASTRAL[ord(m.group())-0x10000])
    if not positions:return unicodedata.normalize("NFC",value)
    result=[];start=0
    for end in sorted(positions):
        result.extend((unicodedata.normalize("NFC",value[start:end]),value[end]));start=end+1
    result.append(unicodedata.normalize("NFC",value[start:]))
    return "".join(result)


def normalize_filename(value):
    return normalize_portable(value)


def historical_filename(name):
    if not isinstance(name,str) or not name or name!=name.strip(" ."):return False
    # Old filename cleanup could remove a format character after NFC,
    # creating a safe, but decomposed, saved name. Preserve it verbatim.
    if any(not filename_character_allowed(ch) or ch in '<>:"/\\|?*' for ch in name) or len(name.encode("utf-8"))>200:
        return False
    dot=name.rfind(".");base=name[:dot]
    return (dot>0 and name[dot:] in _EXTENSIONS and bool(base.strip(" ."))
            and not re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])",base))


def exact_filename_required(name):
    stem=name[:name.rfind(".")]
    return (name!=normalize_portable(name) or any(_new_filename_character(ch) or ch in "\u2028\u2029" for ch in stem)
            or not stem.strip(_JS_EDGE))


def _dimension(w,h):
    return 0<w and 0<h and w*h<=32_000_000


def _png_end(data):
    n=len(data)
    if n<45 or data[:8]!=b"\x89PNG\r\n\x1a\n":return None
    p=8;header=False;palette=False;idat=False;idat_finished=False;payload=0;colour=None;depth=None
    while p+12<=n:
        count=int.from_bytes(data[p:p+4],"big");tag=data[p+4:p+8]
        body=p+8;end=body+count;next_p=end+4
        if next_p>n or not re.fullmatch(rb"[A-Za-z]{4}",tag) or tag[2]&32:return None
        if zlib.crc32(memoryview(data)[p+4:end])!=int.from_bytes(data[end:next_p],"big"):return None
        if not header:
            if tag!=b"IHDR" or count!=13:return None
            w=int.from_bytes(data[body:body+4],"big");h=int.from_bytes(data[body+4:body+8],"big")
            depth,colour,compression,filt,interlace=data[body+8:end]
            if (not _dimension(w,h) or colour not in {0,2,3,4,6}
                or depth not in {0:(1,2,4,8,16),2:(8,16),3:(1,2,4,8),4:(8,16),6:(8,16)}[colour]
                or compression!=0 or filt!=0 or interlace not in (0,1)):return None
            header=True
        elif tag==b"IHDR":return None
        elif tag==b"PLTE":
            if palette or idat or colour in (0,4) or not count or count%3 or count>768 or (colour==3 and count//3>2**depth):return None
            palette=True
        elif tag==b"IDAT":
            if idat_finished or (colour==3 and not palette):return None
            idat=True;payload+=count
        elif tag==b"IEND":
            return next_p if count==0 and idat and payload>0 else None
        else:
            if not tag[0]&32:return None
            if idat:idat_finished=True
        p=next_p
    return None


_JPEG_SOF={192,193,194,195,197,198,199,201,202,203,205,206,207}


def _jpeg_end(data):
    n=len(data)
    if n<12 or data[:2]!=b"\xff\xd8":return None
    p=2;frame=False;scan=False;entropy=False
    while p<n:
        if scan:
            at=data.find(b"\xff",p)
            if at<0:return None
            if at>p:entropy=True
            p=at
        if data[p]!=255:return None
        while p<n and data[p]==255:p+=1
        if p>=n:return None
        marker=data[p];p+=1
        if scan and marker==0:
            entropy=True;continue
        if scan and 208<=marker<=215:continue
        if scan:
            if not entropy:return None
            scan=False
        if marker==217:return p if frame and entropy else None
        if marker in (0,216) or 208<=marker<=215:return None
        if marker==1:continue
        if p+2>n:return None
        count=int.from_bytes(data[p:p+2],"big");end=p+count
        if count<2 or end>n:return None
        if marker in _JPEG_SOF:
            if count<11:return None
            h=int.from_bytes(data[p+3:p+5],"big");w=int.from_bytes(data[p+5:p+7],"big");components=data[p+7]
            if not _dimension(w,h) or components==0 or count!=8+3*components:return None
            frame=True
        if marker==218:
            if not frame or count<8 or not data[p+2] or count!=6+2*data[p+2]:return None
            scan=True;entropy=False
        p=end
    return None


def _u24(data,p):
    return data[p]+(data[p+1]<<8)+(data[p+2]<<16)


def _webp_dimensions(data,tag,p,size):
    if tag==b"VP8L" and size>=5 and data[p]==47:
        bits=int.from_bytes(data[p+1:p+5],"little")
        if bits>>29:return None
        w=(bits&16383)+1;h=((bits>>14)&16383)+1
    elif tag==b"VP8 " and size>=10 and not data[p]&1 and data[p+3:p+6]==b"\x9d\x01\x2a":
        w=int.from_bytes(data[p+6:p+8],"little")&16383;h=int.from_bytes(data[p+8:p+10],"little")&16383
    else:return None
    return (w,h) if _dimension(w,h) else None


def _riff_chunks(data,p,end):
    while p<end:
        if p+8>end:raise ValueError()
        tag=data[p:p+4];size=int.from_bytes(data[p+4:p+8],"little");body=p+8
        after=body+size
        if after+(size&1)>end or size&1 and data[after]!=0:raise ValueError()
        yield tag,body,size
        p=after+(size&1)


def _webp_end(data):
    n=len(data)
    if n<26 or data[:4]!=b"RIFF" or data[8:12]!=b"WEBP":return None
    end=int.from_bytes(data[4:8],"little")+8
    if not 26<=end<=n:return None
    canvas=None;extended=False;animated=False;animation_header=False;images=0;index=0;alpha=False
    try:
        for tag,p,size in _riff_chunks(data,12,end):
            index+=1
            if tag==b"VP8X":
                if index!=1 or size!=10 or data[p]&0xc1 or data[p+1:p+4]!=b"\0\0\0":return None
                canvas=(_u24(data,p+4)+1,_u24(data,p+7)+1)
                if not _dimension(*canvas):return None
                extended=True;animated=bool(data[p]&2)
            elif tag in (b"VP8 ",b"VP8L"):
                dims=_webp_dimensions(data,tag,p,size)
                if animated or images or dims is None or canvas and dims!=canvas or not extended and index!=1:return None
                if alpha and tag!=b"VP8 ":return None
                images+=1
            elif tag==b"ALPH":
                if not extended or animated or images or alpha or size==0:return None
                alpha=True
            elif tag==b"ANIM":
                if not extended or not animated or animation_header or images or size!=6:return None
                animation_header=True
            elif tag==b"ANMF":
                if not animation_header or size<16:return None
                x,y=2*_u24(data,p),2*_u24(data,p+3)
                dims=(_u24(data,p+6)+1,_u24(data,p+9)+1)
                if not _dimension(*dims) or x+dims[0]>canvas[0] or y+dims[1]>canvas[1] or data[p+15]&0xfc:return None
                frame_image=False;frame_alpha=False
                for ft,fp,fs in _riff_chunks(data,p+16,p+size):
                    if ft==b"ALPH":
                        if frame_alpha or frame_image or fs==0:return None
                        frame_alpha=True
                    elif ft in (b"VP8 ",b"VP8L"):
                        if frame_image or frame_alpha and ft!=b"VP8 " or _webp_dimensions(data,ft,fp,fs)!=dims:return None
                        frame_image=True
                if not frame_image:return None
                images+=1
            elif not extended and index==1:return None
    except ValueError:return None
    return end if images and (not animated or animation_header) else None


def original_envelope(data,mime):
    """Return the end of a supported complete image envelope, or None.

    Validate bounded dimensions and structural integrity without decoding
    pixels. A historical suffix remains opaque and is never discarded.
    """
    if not isinstance(data,bytes) or not 0<len(data)<=12*1024*1024:return None
    if mime=="application/pdf":
        return len(data) if re.match(rb"^%PDF-[12]\.\d\b",data[:24]) and b"%%EOF" in data[-2048:] else None
    if mime=="image/png":return _png_end(data)
    if mime=="image/jpeg":return _jpeg_end(data)
    if mime=="image/webp":return _webp_end(data)
    return None
