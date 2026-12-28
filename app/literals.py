"""Protect inline identifiers and check numeric values across English/Chinese word order."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import re
from .language import CONTACT

_MONTHS="January February March April May June July August September October November December".split()
_MONTH={word.lower():i for i,name in enumerate(_MONTHS,1) for word in (name,name[:3])}
_MONTH["sept"]=9
_m="(?:"+"|".join(sorted(_MONTH,key=len,reverse=True))+r")\.?"
_d=r"(?:[12]\d|3[01]|0?[1-9])"
_day=rf"(?:(?P<day>{_d})(?:st|nd|rd|th)?\s+(?P<name>{_m})|(?P<month>{_m})\s+(?P<num>{_d})(?:st|nd|rd|th)?)"
DATE=re.compile(rf"(?i)\b{_day}(?:,?\s+(?P<year>(?:19|20)\d\d))?\b")
VALUE=re.compile(r"\d{1,2}:\d{2}(?::\d{2})?|\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d+(?:[,.]\d+)*%?")
MONEY=re.compile(r"(?i)(?:US\$|USD\s*|[$€£¥])\s*\d+(?:[,.]\d+)*")
_CODE=re.compile(r"""["“][A-Za-z][A-Za-z0-9._ /+#-]{1,43}\d[A-Za-z0-9._ /+#-]{0,28}["”]""")
_BRAND=re.compile(r"\b(?:[A-Z][a-zA-Z0-9]+ (?:Studio|Cloud|Suite)|OpenAI|Codex)\b")
_PRODUCT=re.compile(r"\b(?:[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}|[A-Za-z]*[a-z][A-Z]{2,}[a-zA-Z0-9]*"
                    r"|[A-Z]{2,}[a-z]{2,}[A-Z][a-zA-Z0-9]*)\b")
_ALIASES=("ABC","XYZ","DEF","GHJ","JKL","MNO","PQR","RST","UVW","BCD","EFG","HJK","KLM","NPQ","VWX","YZX")
_DIGITS={"zero":0,"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,
         "nine":9,"ten":10,"eleven":11,"twelve":12,"twenty":20,"hundred":100}
_COUNT_WORDS=re.compile(r"(?i)\b("+"|".join(_DIGITS)+r")\b")
_TECH=re.compile(r"(?i)\b(?:API|SDK|Codex|OpenAI|software|database|plaintext|token|workflow|"
                 r"coding agent|local history|revoked?|prompt|application|billing|dashboard)\b")
_TERMS={
    "api usage":"API 用量", "api key":"API 密钥", "key exposure":"密钥泄露",
    "coding agent":"编程智能体", "skill instruction":"技能指令",
    "plaintext key":"明文密钥", "prompt":"提示词",
}
_MARK=re.compile(r"(?i)\b(?:"+"|".join(sorted(_TERMS,key=len,reverse=True))+r")\b")


def date_zh(match):
    month=_MONTH[(match["month"] or match["name"]).lower().rstrip(".")]
    year=match["year"]
    day=int(match["day"] or match["num"])
    return (year+"年" if year else "")+str(month)+"月"+str(day)+"日"


def _amount(match):
    value=match[0]
    number=VALUE.search(value)[0]
    if value.lower().startswith(("us$","usd")):
        return number+"美元"
    return value


def parts(text,*,shield=False):
    """Non-overlapping spans with their exact target. Never annotate a URL twice."""
    candidates=[]
    for pattern,target in ((CONTACT,lambda m:m[0]),(_CODE,lambda m:"“"+m[0][1:-1]+"”"),
                           (_BRAND,lambda m:m[0]),(_PRODUCT,lambda m:m[0])):
        for m in pattern.finditer(text):
            candidates.append((m.start(),m.end(),target(m)))
    if _TECH.search(text):
        for m in _MARK.finditer(text):
            candidates.append((m.start(),m.end(),_TERMS[m[0].lower()]))
    if shield:
        for pattern,target in ((DATE,date_zh),(MONEY,_amount),(VALUE,lambda m:m[0])):
            for m in pattern.finditer(text):
                candidates.append((m.start(),m.end(),target(m)))
    last=0
    for start,end,target in sorted(candidates,key=lambda s:(s[0],-s[1])):
        if start>=last:
            last=end
            yield start,end,target


def protect(text,shield=False):
    aliases={}
    tags=iter(code for code in _ALIASES if code not in text.upper())
    start=0
    result=[]
    for a,b,value in parts(text,shield=shield):
        tag=next(tags,None)
        if not tag:
            break
        result.extend((text[start:a],tag))
        start=b
        aliases[tag]=value
    result.append(text[start:])
    return "".join(result),aliases


@lru_cache(maxsize=32)
def _alias_match(code):
    return re.compile(r"(?i)(?<![a-z])"+r"\s*".join(code)+r"(?![a-z])")


def restore(text,aliases):
    for tag,original in aliases.items():
        text,n=_alias_match(tag).subn(lambda _:original,text)
        if n!=1:
            return ""
    return text


def _value_key(raw):
    """Normalize formatting for equality only, never copy by ordinal position."""
    if ":" in raw:
        return ("clock",*(int(x) for x in raw.split(":")))
    if "-" in raw or "/" in raw:
        return ("date",*(int(x) for x in re.split("[-/]",raw)))
    value=raw.rstrip("%").replace(",","")
    if "." in value:
        value=value.rstrip("0").rstrip(".")
    return ("%" if raw.endswith("%") else "number",value.lstrip("0") or "0")


def exact_values(source,output):
    # An English month is a new numeric token in Chinese. Convert it before
    # comparing, and allow reordered dates and counts with equivalent values.
    expected=defaultdict(list)
    for raw in VALUE.findall(DATE.sub(date_zh,source)):
        expected[_value_key(raw)].append(raw)
    extra=[str(_DIGITS[m[0].lower()]) for m in _COUNT_WORDS.finditer(source)]
    if not expected and not VALUE.search(output):
        return output
    if sum(map(len,expected.values()))==1 and not VALUE.search(output):
        digit=next(iter(expected.values()))[0]
        if re.fullmatch("[1-9]",digit):
            symbol="零一二三四五六七八九"[int(digit)]
            if output.count(symbol)==1:
                output=output.replace(symbol,digit)
    valid=True
    def normalize(match):
        nonlocal valid
        raw=match[0]
        pool=expected.get(_value_key(raw))
        if pool:
            return pool.pop(0)
        if raw in extra:
            extra.remove(raw)
        else:
            valid=False
        return raw
    revised=VALUE.sub(normalize,output)
    return revised if valid and not any(expected.values()) else ""


def polish_domain(source,result):
    if not _TECH.search(source):
        return result
    if re.search(r"(?i)\bkey\b",source):
        result=re.sub(r"(?:这把|这个|该把)?钥匙","密钥",result)
        result=result.replace("取取密钥","获取密钥").replace("密钥曝光","密钥泄露")
    if re.search(r"(?i)\b(?:enter|install|run|use|open|software|data)\b.*\bapplication\b",source):
        result=result.replace("申请","应用程序")
    if "local history" in source.casefold():
        result=result.replace("地方历史","本地历史记录").replace("当地历史","本地历史记录")
    if "revok" in source.casefold():
        result=result.replace("吊销","撤销")
    return result.replace("负结余","负余额").replace("当地Codex","本地 Codex").replace("帐户","账户")
