"""Classify OCR lines before layout, translation and cache lookup."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata

APP = Path(__file__).resolve().parent
MODEL = APP.parent / "assets" / "translation"
TERMS = json.loads((APP / "terms.json").read_text(encoding="utf-8"))
ROLES = {
    "detective": "侦探", "private detective": "私家侦探", "investigator": "调查员",
    "inspector": "督察", "police officer": "警官", "officer": "警官", "sheriff": "警长",
    "guard": "守卫", "soldier": "士兵", "captain": "队长", "chief": "首领",
    "doctor": "医生", "nurse": "护士", "reporter": "记者", "teacher": "老师",
    "student": "学生", "friend": "朋友", "stranger": "陌生人", "villager": "村民",
    "merchant": "商人", "innkeeper": "旅店老板", "bartender": "酒保", "barkeep": "酒保",
    "waiter": "服务员", "waitress": "服务员", "shopkeeper": "店主", "trader": "商人",
    "blacksmith": "铁匠", "wayfarer": "旅人", "traveler": "旅行者", "traveller": "旅行者",
    "narrator": "旁白", "witness": "目击者", "suspect": "嫌疑人", "lawyer": "律师",
    "receptionist": "接待员", "manager": "经理", "adventurer": "冒险者", "healer": "治疗师",
    "farmer": "农夫", "chef": "厨师", "knight": "骑士", "mage": "法师", "mayor": "市长",
    "priest": "神父", "monk": "僧侣", "prince": "王子", "princess": "公主", "king": "国王",
    "queen": "女王", "elder": "长老", "hunter": "猎人", "monarch": "君主",
    "unknown": "神秘人", "player": "玩家", "you": "你",
}
for role, zh in ROLES.items():
    TERMS.setdefault(role, zh)

# Standard Mandarin syllables without tones. Ambiguous short English forms
# and known controls are checked separately, e.g. 'can', 'you', 'menu'.
_SYLLABLES = frozenset("""
a ai an ang ao e ei en eng er o ou m n ng hm hng
ba bai ban bang bao bei ben beng bi bian biao bie bin bing bo bu
pa pai pan pang pao pei pen peng pi pian piao pie pin ping po pou pu
ma mai man mang mao me mei men meng mi mian miao mie min ming miu mo mou mu
fa fan fang fei fen feng fo fou fu
da dai dan dang dao de dei den deng di dia dian diao die ding diu dong dou du duan dui dun duo
ta tai tan tang tao te tei teng ti tian tiao tie ting tong tou tu tuan tui tun tuo
na nai nan nang nao ne nei nen neng ni nian niang niao nie nin ning niu nong nou nu nv nuan nue nve nuo nun
la lai lan lang lao le lei leng li lia lian liang liao lie lin ling liu lo long lou lu lv luan lue lve lun luo
ga gai gan gang gao ge gei gen geng gong gou gu gua guai guan guang gui gun guo
ka kai kan kang kao ke ken keng kong kou ku kua kuai kuan kuang kui kun kuo
ha hai han hang hao he hei hen heng hong hou hu hua huai huan huang hui hun huo
ji jia jian jiang jiao jie jin jing jiong jiu ju juan jue jun
qi qia qian qiang qiao qie qin qing qiong qiu qu quan que qun
xi xia xian xiang xiao xie xin xing xiong xiu xu xuan xue xun
zha zhai zhan zhang zhao zhe zhei zhen zheng zhi zhong zhou zhu zhua zhuai zhuan zhuang zhui zhun zhuo
cha chai chan chang chao che chen cheng chi chong chou chu chua chuai chuan chuang chui chun chuo
sha shai shan shang shao she shei shen sheng shi shou shu shua shuai shuan shuang shui shun shuo
ran rang rao re ren reng ri rong rou ru rua ruan rui run ruo
za zai zan zang zao ze zei zen zeng zi zong zou zu zuan zui zun zuo
ca cai can cang cao ce cen ceng ci cong cou cu cuan cui cun cuo
sa sai san sang sao se sen seng si song sou su suan sui sun suo
ya yan yang yao ye yi yin ying yo yong you yu yuan yue yun
wa wai wan wang wei wen weng wo wu
""".split())
_STRONG = frozenset("""
ni nin hao ma ba shi shen me zhe ge zhi jiao ming zi zhong guo ren ta men wo bu le bei jing shang hai
zai jian xie xia xian xiao xiang wei tian yin pin ying ke ai qing de na li guang cheng shuo dou jiu yao
guai neng lai qu dui qi zen yang shei shui mei hen wan zhang chen wang zhao huang zhen xin wu ling jia
""".split()) - set("me men ai he you she can an sun long song go hang fan to tin".split())
_TONE = re.compile("[āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜüńňǹ]")
_WORD = re.compile("[a-z]+")
_SPACE = re.compile(r"\s+")
_ALT = re.compile(r"^([\w.\- '’]{1,29}?)\s*[|｜¦]\s*([a-zA-Z ]{2,19})$")
_ROLE_SUFFIX = re.compile(r"^(.{1,26}?)\s+(?:[Il1]\s+)?(" +
                          "|".join(sorted(ROLES,key=len,reverse=True)) + r")$", re.I)
_NAME = re.compile(r"(?:[A-Z][\w.'’\-]{1,22})(?: [A-Z][\w.'’\-]{1,22}){0,2}$")
_CHINESE = re.compile(r"[\u3400-\u9fff]")
_EAST_ASIAN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]+")
CONTACT = re.compile(r"(?ai)(?:[\w.+-]+@[\w-]+(?:\.[\w-]+)+|"
                     r"(?:https?://|www\.)[a-z0-9%/:#=&+@_~.,!?;$-]+(?<![.,!?;:]))")
_KEYS = re.compile(r"(?i)(?:f\d{1,2}|esc(?:ape)?|tab|ctrl|alt|shift|end|caps ?lock|space(?: ?bar)?|"
                   r"enter|return|backspace|wasd|lmb|mmb|rmb|mouse ?[1-5]|d-pad|lb|rb|lt|rt|ls|rs|l[123]|r[123])")
_HUD = set("""hp mp xp exp sp fps ms s sec secs min mins hr hrs h hz khz mhz ghz mb gb tb kb mbps kbps bps
m km cm mm yd yds mi ft mph kg lb lbs g mg ml l px dpi x y z v ping cpu gpu ram vram latency frametime
uid id uid fps time am pm utc gmt ver version build k b lv lvl combo dmg atk def crit rpm kph kmh speed
n ne nw sw se w e hd uhd hdmi dx vulkan vfx mb memory temp usage upload download date server ip
""".split())
_STOPS = set("the an of to a as in at and or if is it for with that this from into their these our his her he she they were are was so by very its your".split())
_KNOWN_SHORT = set("hi hey oh ah ahh ha no ok yes up on off go map act all add low run day use bag new one two now who try why buy see got how not out can you log box red end win key tip tap sit end hot inn bid fog ice joy sun fly pet win die pay men gas big eat get let may put set cry far air get hit dig ask sex sir man mum dad sad mad say see way npc pet bag tie aim god job sky fly top bet few own cut tea war gem cat dog axe fox hut ore bed hat art old nay tea yay wow huh bye inn eat".split())


@lru_cache(maxsize=1)
def _words():
    # Reuse the shipped OPUS vocabulary instead of adding a dictionary package.
    vocab = json.loads((MODEL/"model"/"shared_vocabulary.json").read_text(encoding="utf-8"))
    return {x[1:] for x in vocab if x.startswith("▁") and x[1:].isascii()
            and x[1:].isalpha() and x[1:].islower() and len(x)>3} | {
        word for key in TERMS for word in _WORD.findall(key)
    } | _KNOWN_SHORT | _STOPS


def wordlike(word):
    return word in _words() or any(word.endswith(e) and word[:-len(e)] in _words()
                                    for e in ("s", "es", "ed", "ing"))


@lru_cache(maxsize=4096)
def _phonetic(word):
    if word in _SYLLABLES:
        return (1, int(word in _STRONG))
    if len(word)>40 or len(word)<4 or wordlike(word):
        return (0, 0)
    best = {0:(0,0)}
    for i in range(len(word)):
        if i not in best:
            continue
        size,strength = best[i]
        for j in range(i+2, min(len(word),i+6)+1):
            part = word[i:j]
            if part in _SYLLABLES:
                val=(size+1, strength+int(part in _STRONG))
                if j not in best or (val[1],-val[0]) > (best[j][1],-best[j][0]):
                    best[j]=val
    return best.get(len(word),(0,0))


@lru_cache(maxsize=2048)
def pinyin(text):
    s=text.casefold().replace("u:","v")
    marked=bool(_TONE.search(s) or re.search(r"[a-z][1-5](?:\b|[a-z])",s))
    if marked:
        s=re.sub("[üǖǘǚǜ]","v",s)
        s="".join(c for c in unicodedata.normalize("NFD",s) if not unicodedata.combining(c))
    words=_WORD.findall(s)
    if not words:
        return False
    # Avoid misreading common English as pinyin ('Can you', 'Game', 'Menu').
    if not marked and (s.strip(" .?!,") in TERMS or all(wordlike(w) for w in words)):
        return False
    vals=[_phonetic(word) for word in words]
    n=sum(v[0] for v in vals)
    hits=sum(bool(v[0]) for v in vals)
    clues=sum(v[1] for v in vals)
    if marked and hits==len(words) and (clues or n>1):
        return True
    return (hits==len(words) and n>=2 and
            (clues>0 or sum(not wordlike(w) for w in words)>=2 or n>=3)) or (
            n>=4 and hits>=len(words)-1 and clues>=2)


def split_speaker(text):
    """Return a name, an English role and body. Never invent a Chinese name."""
    if ":" not in text and "：" not in text:
        return "", "", text
    head, body = re.split("[:：]",text,maxsplit=1)
    head, body = head.strip(), body.strip()
    if not body or not head or len(head)>48 or not re.search("[a-zA-Z]",body):
        return "", "", text
    if head.lower() in ROLES:
        return "",head.lower(),body
    m=_ALT.fullmatch(head) or _ROLE_SUFFIX.fullmatch(head)
    if m and m[2].strip().lower() in ROLES:
        return m[1].strip(),m[2].strip().lower(),body
    if _NAME.fullmatch(head) and head.casefold() not in TERMS and (
        not wordlike(head.lower()) or " " not in head and body[0].isupper() and body[-1] in ".?!"):
        return head,"",body
    return "", "", text


def speaker_prefix(name, role):
    return (name+("｜" if name and role else "")+ROLES.get(role,"")+"：") if name or role else ""


def clean(text):
    s = _SPACE.sub(" ", text.replace("’","'").replace("‘","'").replace("｜","|")
                   .replace("：",":").replace("¦","|")).strip()
    # OCR may lose the space when a differently coloured link follows a
    # preposition. Limit the repair to strong word/link boundaries.
    s=re.sub(r"\b(by|via|from|at|or|and|with)(?=[A-Z][a-zA-Z0-9]+-)",r"\1 ",s)
    # Thin 'I' glyphs can be read as a vertical rule. Only correct a
    # grammatical subject, leaving "Name | Role" and keycaps untouched.
    s=re.sub(r"\b((?i:do|can|should|could|would|am|did|will|may|must)) [l|] (?=[a-z])",r"\1 I ",s)
    s=re.sub(r"(^|[.!?:] )([l|]) (?=(?:am|was|have|had|need|think|found|will|can|don't|"
             r"want|would|hope|know|saw|remember|can't|did|could|should|must)\b)",r"\1I ",s)
    s=re.sub(r"(^|[.!?:] )\|(?='(?:m|ve|d|ll)\b)",r"\1I",s)
    s=re.sub(r"\bAP[l1](?=\b|s\b)","API",s)
    s=re.sub(r"\bOpenA[l1]\b","OpenAI",s)
    s=re.sub(r"\b([A-Za-z]{3,})(?=workflow\b)",r"\1 ",s)
    s=re.sub(r"\b(?:[Il]l|l|1)'(?=m\b|ve\b|d\b|ll\b)","I'",s)
    s=re.sub(r"(?<!\S)'(?=m\s+[a-z])","I'",s)
    s=re.sub(r"\bl\s*(?=(?:used|shared|submitted|noticed|received|checked|found|have|will|am)\b)","I ",s)
    s=re.sub(r"(?<=[.!?])(?=(?:I(?:[' ]|$)|[A-Z][a-z]{2,}\s))"," ",s)
    s=re.sub(r"\b(?:biling|skil|skils)\b",lambda m:{"biling":"billing","skil":"skill",
             "skils":"skills"}[m[0]],s)
    # A tab icon and its close glyph can be recognized as separate letters.
    if s.endswith((" ×"," ✕"," ×️")):
        s=re.sub(r"^[A-Z] (?=[A-Z])","",s.rsplit(" ",1)[0])
    return re.sub(r'^[.•·]\s+(?=[A-Za-z])','',s)


def english_span(text):
    """A bilingual heading may switch language halfway through its last line."""
    if not _EAST_ASIAN.search(text):
        return text
    keep=[]
    for value in _EAST_ASIAN.split(text):
        value=re.sub(r"[\s(（\[【]+(?:\d{1,4}[-./]?)?$","",value).strip(" 、，。；：()（）")
        words=_WORD.findall(value.casefold())
        if len(words)>=3 and len("".join(words))>=10 and meaningful(value):
            keep.append(value)
    return " ".join(keep) or text


@lru_cache(maxsize=4096)
def meaningful(text):
    """Reject readouts, key caps, tags, OCR artifacts and romanized Chinese."""
    s = clean(text)
    if "@" in s or "://" in s or "www." in s:
        plain=CONTACT.sub(" ",s).strip(" <>.,:;!?'\"()")
        if plain!=s.strip(" <>.,:;!?'\"()"):
            # A sender header is not prose. An address inside prose must not
            # suppress the surrounding line or the rest of its paragraph.
            if len(_WORD.findall(plain.casefold()))<3 or _NAME.fullmatch(plain):
                return False
            s=plain
    if not s or len(s)>550 or re.search(
            r"(?i)https?://|www\.|view-source:|\S+@\S+\.|[\u3040-\u30ff\u3400-\u9fff]"
            r"|\b[\w-]+\.(?:com|net|org|gg|cn|io|me|dev|co|jp|exe|pdf|zip|rar|py|dll|html?|jpg|png|mp4)\b"
            r"|^[\w.@#-]+_[\w.@#-]+$|^\w+\\|(?:[A-Za-z]:\\)|^@\w+",s):
        return False
    _, _, body = split_speaker(s)
    lower=body.casefold()
    word=lower.strip(' \t.?!,:;…\'"[]()<>~')
    words=_WORD.findall(lower)
    if not words or not word:
        return False
    if (_KEYS.fullmatch(word) and word not in {"return","enter"} or
            re.fullmatch(r"(?:[a-z]\s*\+\s*)*[a-z]",word)):
        return False
    if word in {"fps","ping","gpu","cpu","ms","id","uid","hz","hp","mp","xp","lv","lvl",
                "ming","wang","zhong","ling","zhang","chen","zheng","yang","john","codex",
                "discord","google","youtube","gmail","steam","nitro","github","openai"}:
        return False
    # Standalone build badges frequently include capitalised edition names.
    # Leave action sentences containing the same version string untouched.
    if re.fullmatch(r"[A-Z]{2,10}-v?\d+(?:\.\d+){1,3}(?: [A-Z][A-Za-z]{1,20}){0,3}",body):
        return False
    if re.search(r"\d",word) and all(x in _HUD or len(x)==1 for x in words):
        return False
    if re.fullmatch(r"[\d\W_]+",word) or re.search(r"\b\w*[_#]\w*\d{2,}\b",word):
        return False
    if word in TERMS:
        return True
    if pinyin(body) or len(''.join(words))<2:
        return False
    if all(w in _HUD or len(w)==1 for w in words) and word not in _KNOWN_SHORT:
        return False
    if re.fullmatch(r"[0-9oOlIiSsBbZz|\W_]+",body) and (any(c.isdigit() for c in body)
                                                           or not wordlike(word)):
        return False
    if re.search(r"(?i)([a-z])\1{3,}",body) or len(re.findall(r"[^a-zA-Z0-9\s.,:?!'’/()\[\]\-+%]",body))>max(1,len(body)//8):
        return False
    if len(words)==1:
        token=words[0]
        if token in _STOPS or token in _HUD or re.search(r"[a-z]\d[a-z]|[a-z]{3,}\d{3,}",lower):
            return False
        if len(token)<=3:
            return token in _KNOWN_SHORT or token in TERMS
        if wordlike(token):
            return True
        # Very short unfamiliar labels are often broken glyphs or usernames.
        # More unusual English compounds get a chance to settle below.
        return (len(token)>=7 and re.search("[aeiouy]",token) is not None and
                not re.search(r"[^aeiouy]{5,}",token) and not any(c.isdigit() for c in body)
                and (body.isupper() or body.islower()) and not _phonetic(token)[0])
    known=sum(wordlike(w) for w in words)
    if not known or known*3 < len(words):
        return False
    if all(len(w)<=2 for w in words) and not any(x in _KNOWN_SHORT or x in TERMS for x in words):
        return False
    if re.fullmatch(r"[A-Z\d\s+\[\]/_\-]+",body) and all(
        w in _HUD or len(w)<=1 or _KEYS.fullmatch(w) for w in words):
        return False
    return True


def useful_output(source, translated):
    """Only display a Chinese translation that actually adds information."""
    if not translated or not _CHINESE.search(translated):
        return False
    if re.search(r"[\ue000-\uf8ff\ufffd]|([\u3400-\u9fff])\1{3,}",translated):
        return False
    return clean(source).casefold()!=clean(translated).casefold()
