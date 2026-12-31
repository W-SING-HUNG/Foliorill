"""Build local language resources and pre-rendered English pages with Python's standard library."""
from __future__ import annotations
import argparse
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]
LANGUAGES=('zh-CN','en')
PAGES=('index','guide','demo','not-found','auth','app','import','backup','pass')
ATTRIBUTES={'title','aria-label','aria-description','placeholder','alt','content','aria-valuetext','data-session-label','data-short-label'}
KEY=re.compile(r'^[A-Za-z][A-Za-z0-9_.-]*$')
PLACEHOLDER=re.compile(r'\{([A-Za-z0-9_]+)\}')
VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}

def unique(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError(f'Duplicate translation entry: {key}')
        result[key]=value
    return result

def catalog():
    entries={}
    for source in sorted((ROOT/'locales').glob('*.json')):
        data=json.loads(source.read_text(encoding='utf-8'),object_pairs_hook=unique)
        if not isinstance(data,dict):raise ValueError(f'{source}: expected a translation object')
        for key,value in data.items():
            if not KEY.fullmatch(key) or key in entries:raise ValueError(f'{source}: invalid or duplicate key {key!r}')
            if not isinstance(value,dict) or set(value)!=set(LANGUAGES) or any(not isinstance(s,str) or not s.strip() for s in value.values()):
                raise ValueError(f'{source}: {key} requires two nonempty strings')
            if sorted(PLACEHOLDER.findall(value['zh-CN']))!=sorted(PLACEHOLDER.findall(value['en'])):
                raise ValueError(f'{source}: different placeholders in {key}')
            entries[key]={lang:value[lang] for lang in LANGUAGES}
    return dict(sorted(entries.items()))

class Page(HTMLParser):
    """Only explicitly marked text leaves and allowed attributes are localized."""
    def __init__(self,entries,language,source):
        super().__init__(convert_charrefs=False)
        self.entries,self.language,self.source=entries,language,source
        self.parts=[];self.text_leaf=None;self.locale_select=False
    def translate(self,key):
        if key not in self.entries:raise ValueError(f'{self.source}: unknown key {key}')
        value=self.entries[key][self.language]
        if PLACEHOLDER.search(value):raise ValueError(f'{self.source}: static label {key} cannot contain placeholders')
        return value
    def tag(self,tag,attrs,closed=False):
        if self.text_leaf is not None:raise ValueError(f'{self.source}: nested markup inside text translation {self.text_leaf}; mark leaves instead')
        mapping=dict(attrs);changed=False
        if tag=='html':mapping['lang']=self.language;changed=True
        if tag=='select' and 'data-locale-select' in mapping:self.locale_select=True
        if tag=='option' and self.locale_select:
            mapping.pop('selected',None)
            if mapping.get('value')==self.language:mapping['selected']=None
            changed=True
        if tag=='a' and mapping.get('data-locale-choice'):
            mapping['aria-current']='true' if mapping['data-locale-choice']==self.language else 'false';changed=True
        for image_attr in ('src','srcset','width','height'):
            alternate=mapping.get('data-en-'+image_attr)
            if alternate is None:continue
            if tag not in ('img','source') or tag=='source' and image_attr=='src':raise ValueError(f'{self.source}: alternate attributes require an image or picture source')
            image_url=r'/assets/showcase/[A-Za-z0-9.-]+\.webp'
            valid=(bool(re.fullmatch(image_url,alternate)) if image_attr=='src' else
                   (bool(re.fullmatch(image_url,alternate)) or all(re.fullmatch(image_url+r' [1-9][0-9]*[wx]',item.strip()) for item in alternate.split(','))) if image_attr=='srcset' else
                   alternate.isascii() and alternate.isdecimal() and 1<=int(alternate)<=8192)
            if not valid:raise ValueError(f'{self.source}: invalid English image attribute {image_attr}')
            if self.language=='en':mapping[image_attr]=alternate;changed=True
        specification=mapping.get('data-l10n-attr')
        if specification:
            for pair in specification.split(','):
                attribute,sep,key=pair.strip().partition(':')
                if not sep or attribute not in ATTRIBUTES or not key:raise ValueError(f'{self.source}: invalid localized attribute {pair}')
                mapping[attribute]=self.translate(key);changed=True
        text_key=mapping.get('data-l10n')
        if text_key and (tag in VOID or closed):raise ValueError(f'{self.source}: text translation on void element {tag}')
        if changed:
            rendered=''.join(f' {name}' if value is None else f' {name}="{html.escape(value,quote=True)}"' for name,value in mapping.items())
            self.parts.append(f'<{tag}{rendered}{" /" if closed else ""}>')
        else:self.parts.append(self.get_starttag_text())
        if text_key:
            self.parts.append(html.escape(self.translate(text_key),quote=False));self.text_leaf=tag
    def handle_starttag(self,tag,attrs):self.tag(tag,attrs)
    def handle_startendtag(self,tag,attrs):self.tag(tag,attrs,True)
    def handle_endtag(self,tag):
        if self.text_leaf is not None:
            if tag!=self.text_leaf:raise ValueError(f'{self.source}: mismatched translated leaf {tag}')
            self.text_leaf=None
        if tag=='select':self.locale_select=False
        self.parts.append(f'</{tag}>')
    def handle_data(self,data):
        if self.text_leaf is None:self.parts.append(data)
    def handle_entityref(self,name):
        if self.text_leaf is None:self.parts.append('&'+name+';')
    def handle_charref(self,name):
        if self.text_leaf is None:self.parts.append('&#'+name+';')
    def handle_comment(self,comment):
        if self.text_leaf is None:self.parts.append('<!--'+comment+'-->')
    def handle_decl(self,decl):self.parts.append('<!'+decl+'>')
    def handle_pi(self,data):self.parts.append('<?'+data+'>')
    def render(self,text):
        self.feed(text);self.close()
        if self.text_leaf is not None:raise ValueError(f'{self.source}: unterminated translated leaf')
        return ''.join(self.parts)

def validate_literal_references(entries):
    # Localized UI modules use explicit stable keys. Catch a renamed or deleted
    # literal key during generation instead of shipping the fallback key to a user.
    taxonomy=json.loads((ROOT/'web/record-kinds.json').read_text(encoding='utf-8'),object_pairs_hook=unique)
    if set(taxonomy)!={'keys','aliases'} or not isinstance(taxonomy['keys'],dict) or not isinstance(taxonomy['aliases'],dict):
        raise ValueError('Record taxonomy requires stable keys and aliases')
    if not taxonomy['keys'] or any(not name or key not in entries for name,key in taxonomy['keys'].items()):
        raise ValueError('Record taxonomy contains an unknown display message')
    if any(not alias or target not in taxonomy['keys'] or alias in taxonomy['keys'] for alias,target in taxonomy['aliases'].items()):
        raise ValueError('Record taxonomy contains an invalid fixed alias')
    reference=re.compile(r"""\b(t|tn)\(\s*['"]([A-Za-z][A-Za-z0-9_.-]*)['"]\s*(?=[,)])""")
    for source in sorted((ROOT/'web').rglob('*.js')):
        if source.name.endswith('.min.js') or source.name=='messages.js' or 'vendor' in source.parts:continue
        for function,key in reference.findall(source.read_text(encoding='utf-8')):
            if function=='t':ok=key in entries
            else:ok=key in entries or key+'.other' in entries
            if not ok:raise ValueError(f'{source}: unknown message key {key}')

def outputs():
    entries=catalog()
    validate_literal_references(entries)
    module='// Generated from the checked-in language resources.\nexport const messages = '+json.dumps(entries,ensure_ascii=False,sort_keys=True,separators=(',',':'))+';\n'
    yield ROOT/'web/locales/messages.js',module
    for page in PAGES:
        source=ROOT/f'web/{page}.html'
        rendered=Page(entries,'en',source).render(source.read_text(encoding='utf-8'))
        # Validate Chinese labels too, so the source and the generated
        # document use the same message contract.
        Page(entries,'zh-CN',source).render(source.read_text(encoding='utf-8'))
        yield ROOT/f'web/localized/en/{page}.html',rendered

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--check',action='store_true');args=parser.parse_args()
    stale=[]
    for path,content in outputs():
        if args.check:
            if not path.is_file() or path.read_text(encoding='utf-8')!=content:stale.append(str(path.relative_to(ROOT)))
        else:path.parent.mkdir(parents=True,exist_ok=True);path.write_text(content,encoding='utf-8')
    if stale:raise SystemExit('Language resources are out of date: '+', '.join(stale))
    print('Language resources checked.' if args.check else 'Language resources generated.')

if __name__=='__main__':main()
