"""Request-local language negotiation and stable public API problem codes."""
import json
import re
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException

ROOT=Path(__file__).resolve().parents[1]
SUPPORTED=("zh-CN","en")
DEFAULT="zh-CN"
HEADER="x-foliorill-locale"
ALIASES=json.loads(Path(__file__).with_name("api_error_codes.json").read_text("utf-8"))
RECORD_KINDS=json.loads((ROOT/"web"/"record-kinds.json").read_text("utf-8"))
RECORD_KIND_KEYS=RECORD_KINDS["keys"]
RECORD_KIND_ALIASES=RECORD_KINDS["aliases"]

@lru_cache(maxsize=16)
def catalogue(domain):
    return json.loads((ROOT/"locales"/(domain+".json")).read_text("utf-8"))

def locale(value):
    if not isinstance(value,str) or len(value)>40:return None
    tag=value.strip().lower()
    if tag in ("zh","zh-cn","zh-hans","zh-hans-cn","zh-sg"):return DEFAULT
    if re.fullmatch(r"en(?:-[a-z0-9]{1,8})*",tag):return "en"
    return None

def accept_language(value):
    if not isinstance(value,str) or len(value)>1024:return None
    choices=[]
    for index,part in enumerate(value.split(",")[:32]):
        tag,*params=part.strip().split(";")
        selected=locale(tag)
        if not selected:continue
        quality=1.
        for param in params:
            if param.strip().lower().startswith("q="):
                raw=param.strip()[2:]
                if not re.fullmatch(r"(?:0(?:\.\d{0,3})?|1(?:\.0{0,3})?)",raw):quality=0.
                else:quality=float(raw)
        if quality>0:choices.append((-quality,index,selected))
    return min(choices)[2] if choices else None

def explicit_page_language(request):
    if request.url.path in ("/app","/account","/import","/backup"):return None
    values=request.query_params.getlist("lang")
    return locale(values[0]) if len(values)==1 else None

def page_language(request):
    return (explicit_page_language(request)
            or locale(request.cookies.get("foliorill_locale"))
            or accept_language(request.headers.get("accept-language"))
            or DEFAULT)


def api_language(headers):
    explicit=headers.get(HEADER)
    return locale(explicit) or DEFAULT, explicit is not None

def export_language(request):
    selected=request.query_params.getlist("lang")
    if selected:
        if len(selected)!=1 or selected[0] not in SUPPORTED:raise Problem(422,"EXPORT_LANGUAGE_INVALID")
        return selected[0]
    return api_language(request.headers)[0]

def translate(key,lang=DEFAULT,**values):
    domain=key.split(".",1)[0]
    if domain=="service":domain="case"
    if domain=="record":domain="components"
    text=catalogue(domain)[key][lang]
    # Explicit placeholders are controlled by the repository's dictionaries.
    return text.format(**values) if values else text

def record_kind_label(kind,lang=DEFAULT):
    canonical=RECORD_KIND_ALIASES.get(kind,kind) or "记录"
    return translate(RECORD_KIND_KEYS[canonical],lang) if canonical in RECORD_KIND_KEYS else canonical

class Problem(HTTPException):
    def __init__(self,status_code,key,*,headers=None,field=None,row=None,**values):
        self.key,self.field,self.row,self.values=key,field,row,values
        self.code=ALIASES.get(key,key)
        super().__init__(status_code,self.body(DEFAULT,False)["detail"],headers=headers)

    def body(self,lang,explicit):
        values={**self.values}
        if self.field is not None:
            values["field"]=translate("api.field."+self.field,lang)
        reason=translate("api.error."+self.key,lang,**values)
        detail=translate("api.error.IMPORT_ROW_ERROR",lang,row=self.row,reason=reason) if self.row is not None else reason
        result={"detail":detail}
        if explicit or self.code=="ACCOUNT_CHANGED":
            result["code"]=self.code
            if self.field is not None:result["field"]="notes" if self.field=="event_notes" else self.field
            if self.row is not None:result.update(row=self.row,reason=reason)
        return result

    def for_row(self,row):
        return Problem(422,self.key,field=self.field,row=row,**self.values)

def message(status,key,request_headers,*,headers=None,**values):
    from fastapi.responses import JSONResponse
    problem=Problem(status,key,headers=headers,**values)
    lang,explicit=api_language(request_headers)
    response_headers=dict(problem.headers or {})
    if explicit:response_headers["Content-Language"]=lang
    return JSONResponse(problem.body(lang,explicit),status_code=status,headers=response_headers)
