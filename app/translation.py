"""Offline English to Simplified Chinese translation for screen text."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace
import os
import re
import threading

import ctranslate2
import sentencepiece

from .language import MODEL, TERMS, CONTACT, split_speaker, speaker_prefix
from .literals import exact_values, parts as literal_parts, polish_domain, protect, restore
_ENGLISH = re.compile(r"[a-zA-Z]")
_KEY = (r"(?:[A-Z0-9]|F(?:[12]?\d)|WASD|ESC(?:APE)?|TAB|ENTER|RETURN|SPACE(?: ?BAR)?|"
        r"SHIFT|CTRL|CONTROL|ALT|BACKSPACE|DELETE|DEL|HOME|END|PGUP|PGDN|"
        r"LMB|MMB|RMB|MOUSE[1-5]|L[123]|R[123]|LB|RB|LT|RT|D-PAD|LS|RS|"
        r"(?:LEFT|RIGHT) (?:SHIFT|CTRL|ALT)|(?:UP|DOWN|LEFT|RIGHT) ARROW)")
_COMBO = rf"{_KEY}(?:\s*\+\s*{_KEY})*"
_CAP = rf"(?:\[\s*{_COMBO}\s*\]|\(\s*{_COMBO}\s*\)|<\s*{_COMBO}\s*>)"
# Consume the entire shortcut before interpreting "to save" as the action.
# Individually bracketed keys are common in games with rebindable controls.
_BRACKET = rf"{_CAP}(?:\s*\+\s*(?:{_CAP}|{_KEY})(?!\w))*"
# An unbracketed letter in a sentence might be a pronoun or article.
_PROMPT = re.compile(
    rf"(?i:\b(press and hold|press|hold|tap|release|hit|use)\s+"
    rf"({_BRACKET}|(?!(?-i:a|i)\b){_COMBO}(?!\w))(?:\s+to\b)?|({_BRACKET}))"
    rf"|(?<!\w)(F[12]?\d|WASD|ESC|TAB|CTRL|SHIFT|ALT|LMB|RMB|MMB|LB|RB|LT|RT)(?!\w)"
    rf"|(\n+|\||•|(?:\s+/\s+)|\s{{3,}})"
)
_ACTION = {"press and hold": "按住", "press": "按", "hold": "按住", "tap": "轻按",
           "release": "松开", "hit": "按", "use": "使用"}
_NUMBER = re.compile(r"\d+(?:[.,:/\-]\d+)*%?")
_LABEL = re.compile(r"(\d+(?:[.,:/\-]\d+)*%?|[=:：]|\s[-–—]\s|\s{2,})")
_EDGE = re.compile(r"^([^a-zA-Z0-9\u3400-\u9fff]*)(.*?)([^a-zA-Z0-9\u3400-\u9fff]*)$", re.S)
_LOOP = re.compile(r"(.{2,32}?)(?:[,，、 ]*\1){2,}")
_TRAILING = re.compile(r"[.?!…。！？]+$")
_BREAK = re.compile(r"""(?<=[.!?]) +(?=["'“‘(]?[A-Z])""")
_ABBREVIATION = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|St|Capt|Lt|Prof|Jr|Sr|[A-Z])\.$")
_CJK = r"[\u3400-\u9fff]"
_PUNCTUATION = str.maketrans("?!,:;", "？！，：；")
_SHORTCUT = re.compile(rf"^({_COMBO}\s+)(.+)$", re.I)
_WITH_KEY = re.compile(rf"^(.+?) with ({_BRACKET}|{_COMBO})([.!]?)$", re.I)
_UNIT = re.compile(r"(?:fps|hz|khz|ms|s|sec|min|mb|gb|kb|tb|km|km/h|mph|m/s)", re.I)
_REWARD = re.compile(r"(?:you (?:have )?(?:received|gained|earned|obtained)|gained)\s+"
                     r"([\d,]+) (xp|exp|gold|coins|gems)([.!]?)", re.I)
_CACHE_LIMIT = 4096
_ORDER = re.compile(
    r"(?:(?:please|could i (?:get|have)|can i (?:get|have)|i(?:'d| would) like|"
    r"give me|bring me|i'll have|i want)\s+)?"
    r"(?:(?:a|an|some|one)(?: (?:cup|glass|bottle|pint) of)? )?"
    r"(something to (?:drink|eat)|drink|water|coffee|tea|beer|wine|juice|milk|"
    r"bread|food|the usual)(?:,?\s+please)?([.!?…]*)", re.I)
_ORDERS = {"something to drink":"杯喝的", "drink":"杯喝的", "something to eat":"点吃的",
           "food":"点吃的", "bread":"点面包", "tea":"杯茶", "water":"杯水", "milk":"杯牛奶",
           "coffee":"杯咖啡","wine":"杯葡萄酒","juice":"杯果汁","beer":"杯啤酒"}
_OBJECTS = {"healing potion":"瓶治疗药水","health potion":"瓶生命药水","mana potion":"瓶法力药水",
            "potion":"瓶药水","gem":"颗宝石","crystal":"颗水晶","coin":"枚金币","item":"件物品",
            "key":"把钥匙","book":"本书","flower":"朵花","herb":"株草药","apple":"个苹果",
            "letter":"封信","egg":"枚蛋","box":"个箱子","chest":"个宝箱","bottle":"个瓶子"}
_ITEM = "("+ "|".join(map(re.escape,_OBJECTS)) +r")(?:es|s)?"
_COUNTED = re.compile(rf"(collect|gather|find|bring|deliver|use|craft|buy|sell)\s+(\d+)\s+{_ITEM}([.!]?)",re.I)
_TRADE = re.compile(rf"(buy|sell)\s+([\d,]+)\s+{_ITEM}\s+for\s+([\d,]+) (gold coins?|coins?|gold|gems?)([.?!]?)",re.I)
_NEED = re.compile(rf"you (?:still )?need (at least )?(\d+) (more )?{_ITEM}([.!]?)",re.I)
_LEFT = re.compile(r"you have (\d+) (attempts?|try|tries|chances?|life|lives|turns?) (?:left|remaining)([.!]?)",re.I)
_REPLIES=re.compile(r"(?:view|show|see|load) (all )?([\d,]+) (more )?(repl(?:y|ies)|comments?)([.!]?)",re.I)
_MESSAGES=re.compile(r"([\d,]+) (new|unread) (messages?|repl(?:y|ies)|comments?|notifications?)([.!]?)",re.I)
_STAT_CHANGE=re.compile(r"(damage(?: taken| dealt)?|attack speed|movement speed|critical hit chance|"
                        r"health|stamina|mana) (?:is )?(increased|reduced|decreased) by (\d+(?:\.\d+)?%?)([.!]?)",re.I)
_VERBS = dict(collect="收集",gather="采集",find="找到",bring="带来",deliver="送交",
              use="使用",craft="制作",buy="购买",sell="卖出")
_TALK = re.compile(r"(?i)^(?:i\b|i'm|we\b|let's\b|my\b|he\b|she\b|you\b|you'|"
                   r"they\b|don't\b|there\b|do you\b|could\b|would\b|can\b|how\b|"
                   r"what\b|who\b|where\b|why\b|please\b|is it\b)")
_SOCIAL_ACTIONS=re.compile(r"(?i)(?:like|reply|share|edit|upvote|downvote|comment|report|save|follow)\b")
_PRODUCTS=r"(?:(?:these|the|this) )?(?:products?|items?|orders?|goods?|packages?)"
_PARTNER=r"([\w&.-]+(?: [\w&.-]+){0,3}(?<![.]))"
_CONFIRM=r"(?: (?:as soon as|once|after|when) (?:the )?payment (?:has been|is) confirmed)?"
_DISPATCH=re.compile(
    rf"{_PRODUCTS} (?:are|is|will be) (?:(packed|manufactured|produced|made) and )?"
    rf"(?:shipped|dispatched) (?:from|by) (?:the )?{_PARTNER}{_CONFIRM}([.!]?)", re.I)
_DAYS=re.compile(
    r'["“]?Ships? within ([^"]{1,18}?) (business )?days?["”]?\s*(?:are|is|means?) (?:the )?'
    r'estimated (?:number of days|time) from (?:when )?payment is confirmed(?: (?:at|by|on) ([\w.-]+))? '
    r'(?:to|until) (?:the )?(?:item|order|product) is shipped([.!]?)',re.I)
_ANON=re.compile(rf"{_PRODUCTS} shipped (?:by|via|with) (.+?) (?:are|will be) "
                 r"(?:delivered|shipped) anonymously([.!]?)",re.I)
_DOWNLOAD=re.compile(rf'''You (?:can|will be able to) download {_PRODUCTS} from (?:your )?["“]?(.+?)["”]? '''
                     r"(?:(at any time|anytime) )?after (?:the )?payment (?:is|has been) confirmed([.!]?)",re.I)
_PLACE=r"(?:the )?([a-z]+(?: [a-z]+){0,2}?)"
_TURN=rf"turn (left|right) at {_PLACE}"
_ROUTE=re.compile(rf"follow the signs to {_PLACE}(?:,? (?:and |then ){_TURN})?([.!]?)",re.I)
_JUNCTION=re.compile(rf"{_TURN}([.!]?)",re.I)
_CLOSED=re.compile(rf"{_PLACE} is (?:temporarily )?closed for repairs([.!]?)",re.I)
_ORDINAL={"first":"第一","second":"第二","third":"第三","fourth":"第四","fifth":"第五","last":"最后一"}
_EXIT=re.compile(r"take the (first|second|third|fourth|fifth|last) (door|exit|path|road|turn)"
                 r" on (?:the|your) (left|right)([.!]?)",re.I)
_DURATION=r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|hours?|hrs?|h)"
_COUNTDOWN=re.compile(rf"(?:time left|time remaining|remaining time)\s*[:：]\s*{_DURATION}([.!]?)",re.I)
_HOLD=re.compile(rf"(?:press and )?hold(?: ({_BRACKET}|{_COMBO}))? (?:for )?{_DURATION}"
                 r"(?: to (.+?))?([.!]?)",re.I)
_TIMER=re.compile(rf"(respawn(?:ing)?|reconnect(?:ing)?|return(?:ing)?|restart(?:ing)?|"
                  rf"try again|match starts|battle begins|game starts) in {_DURATION}([.!…]*)",re.I)
_TIMED={"respawn":"重生","reconnect":"重新连接","return":"返回","restart":"重新开始",
        "try again":"重试","match starts":"比赛开始","battle begins":"战斗开始","game starts":"游戏开始"}
_PROGRESS=re.compile(r"(.+?)\s*([\[(]\d+\s*/\s*\d+[\])])([.!]?)")
_COMMAND=re.compile(r"(?:(do not|don't|never) )?(open|close|unlock|lock|use|take|find|bring|"
                    r"collect|skip|enter|leave|save|load|resume|start) (?:the )?([a-z]+(?: [a-z]+){0,3})([.!]?)",re.I)
_INTERACT={"open":"打开","close":"关上","unlock":"解锁","lock":"锁上",
           "use":"使用","take":"拿起","find":"找到","bring":"带来","collect":"收集"}
_THINGS={"key","lost key","door","chest","treasure chest","gate","main gate","north gate",
         "east gate","south gate","west gate","castle gate","map","book","letter","potion",
         "quest log","inventory","world map","settings","menu","journal","map screen","backpack",
         "equipment","skill tree","weapon","shield","sword","lever","switch","health potion"}
_TARGETS={**{obj:TERMS[obj] for obj in _THINGS if obj in TERMS},
          "chest":"宝箱", "locked chest":"上锁的宝箱", "supply crate":"补给箱",
          "merchant":"商人", "shopkeeper":"店主","villager":"村民", "npc":"NPC",
          "campfire":"营火", "altar":"祭坛", "portal":"传送门", "terminal":"终端"}
_INTERACTION=re.compile(r"(interact with|talk to|speak to|loot|search|inspect|examine|pick up)"
                        r" (?:the |a |an )?([a-z]+(?: [a-z]+){0,2})([.!]?)",re.I)
_HOLD_ACTION=re.compile(r"(?:press and )?hold to ([a-z ]{2,40})([.!]?)",re.I)
_HOLD_VERBS={"confirm","cancel","skip","skip cutscene","skip the cutscene","continue","start",
             "interact","revive","open","close","attack","aim","sprint","jump","charge","use",
             "pick up","unlock","craft","equip","delete","sell","buy","repair","reload","exit"}


def _game_terms(source,text):
    """Keep the same terminology in an objective and its menu counterpart."""
    if not text:
        return ""
    s=source.casefold()
    if re.search(r"\b(?:treasure|locked|loot) chest\b|\b(?:loot|open|unlock|search|interact with) (?:the |a |this )?chest\b",s):
        text=re.sub("胸膛|胸部|胸腔|箱子","宝箱",text)
    if re.search(r"\b(?:send|copy|attach|print|download|payment|purchase)\b",s) and re.search(r"\breceipts?\b",s):
        text=text.replace("收件副本","收据副本").replace("收条","收据")
    if "quest" in s:
        text=re.sub("寻访日志|探索日志|探险日志|寻求日志","任务日志",text)
    if "your inventory" in s or "inventory slot" in s:
        text=text.replace("库存","物品栏").replace("存货","物品栏")
    if re.search(r"\b(?:enough|need|earn|spend|[0-9]+)\s+gold\b|\bgold coins?\b",s):
        text=text.replace("黄金","金币")
    if re.search(r"\b(?:entering|enter)\b.{0,12}(?:castle|dungeon|tower|cave)\b",s):
        text=text.replace("入住","进入")
    if "equip" in s and "shield" in s:
        text=re.sub("装备起盾|装备盾牌牌|装备护盾","装备盾牌",text)
    if "lever" in s and ("door" in s or "gate" in s):
        text=text.replace("利用杠杆","拉动拉杆").replace("使用杠杆","拉动拉杆")
    return text


def _duration(value,unit):
    name={"s":"秒","m":"分钟","h":"小时"}[unit[0].lower()]
    return value+name


def _command(text):
    """Only compose commands from known actions or concrete game objects."""
    if m:=_INTERACTION.fullmatch(text):
        action,thing,end=m.groups()
        obj=_TARGETS.get(thing.lower())
        if obj:
            return {"interact with":"与"+obj+"互动","talk to":"与"+obj+"交谈","speak to":"与"+obj+"交谈",
                    "loot":"搜刮"+obj, "search":"搜索"+obj, "inspect":"检查"+obj,
                    "examine":"查看"+obj, "pick up":"拾取"+obj}[action.lower()]+end
    if m:=_HOLD_ACTION.fullmatch(text):
        verb=m[1].casefold()
        if verb in _HOLD_VERBS and verb in TERMS:
            return "长按"+TERMS[verb]+m[2]
    m=_COMMAND.fullmatch(text)
    if not m:
        return None
    negative,verb,obj,end=m.groups()
    verb,obj=verb.lower(),obj.lower()
    result=TERMS.get(verb+" the "+obj) or TERMS.get(verb+" "+obj)
    if not result and verb in _INTERACT and obj in _THINGS and obj in TERMS:
        result=_INTERACT[verb]+TERMS[obj]
    if result:
        return ("不要" if negative else "")+result+end


def _counter(text):
    # These change every second. Never put the new number into a previous
    # free-form translation; the order and number of literals may differ.
    if m:=_TRADE.fullmatch(text):
        action,count,item,price,currency,end=m.groups()
        unit="颗宝石" if currency.lower().startswith("gem") else "枚金币"
        amount=count+_OBJECTS[item.lower()]
        cost=price+unit
        phrase=("花费"+cost+"购买"+amount if action.lower()=="buy" else
                "卖出"+amount+"，获得"+cost)
        return ("确认" if end=="?" else "")+phrase+end
    if m:=_HOLD.fullmatch(text):
        key,n,unit,action,end=m.groups()
        target=action and (TERMS.get(action.lower()) or _command(action))
        if not action or target:
            return ("按住"+(" "+key+" " if key else "")+_duration(n,unit)
                    +("以"+target if target else "")+end)
    if m:=_TIMER.fullmatch(text):
        return _duration(m[2],m[3])+"后"+_TIMED[m[1].lower().removesuffix("ing")]+m[4]
    if m:=_COUNTDOWN.fullmatch(text):
        return "剩余时间："+_duration(m[1],m[2])+m[3]
    if m:=_NEED.fullmatch(text):
        more=m[3] or text.lower().startswith("you still ")
        return ("你"+("至少" if m[1] else "")+("还" if more else "")+
                "需要"+m[2]+_OBJECTS[m[4].lower()]+m[5])
    if m:=_LEFT.fullmatch(text):
        unit=m[2].lower()
        amount="条命" if unit.startswith("li") else "个回合" if unit.startswith("turn") else "次机会"
        return "你还剩"+m[1]+amount+m[3]
    if m:=_REPLIES.fullmatch(text):
        name="评论" if m[4].lower().startswith("c") else "回复"
        verb="加载" if text.lower().startswith("load ") else "查看"
        return verb+("全部" if m[1] else "另外" if m[3] else "")+m[2]+"条"+name+m[5]
    if m:=_MESSAGES.fullmatch(text):
        name={"m":"消息","r":"回复","c":"评论","n":"通知"}[m[3][0].lower()]
        return m[1]+"条"+("新" if m[2].lower()=="new" else "未读")+name+m[4]
    if m:=_STAT_CHANGE.fullmatch(text):
        return TERMS[m[1].lower()]+("提高" if m[2].lower()=="increased" else "降低")+m[3]+m[4]
    if m:=_PROGRESS.fullmatch(text):
        base=m[1]
        action=_COUNTED.fullmatch(base)
        if action:
            return (_VERBS[action[1].lower()]+action[2]+_OBJECTS[action[3].lower()]
                    +action[4]+" "+m[2]+m[3])
        target=TERMS.get(base.lower()) or _command(base)
        if target:
            return target+" "+m[2]+m[3]


def _directions(text):
    # Word order matters: "turn left at the inn" is not "turn toward the inn".
    if m:=_EXIT.fullmatch(text):
        number=_ORDINAL[m[1].lower()]
        side="左" if m[3].lower()=="left" else "右"
        route={"door":f"从{side}边{number}扇门进去","exit":f"从{side}边{number}个出口出去",
               "path":f"走{side}边{number}条小路","road":f"走{side}边{number}条路",
               "turn":f"在{number}个路口{side}转"}
        return route[m[2].lower()]+m[4]
    if m:=_ROUTE.fullmatch(text):
        dest=TERMS.get(m[1].lower())
        if dest and not m[2]:
            return "沿路标前往"+dest+m[4]
        if dest and (landmark:=TERMS.get(m[3].lower())):
            return "沿路标前往"+dest+"，在"+landmark+"处"+TERMS["turn "+m[2].lower()]+m[4]
    if m:=_JUNCTION.fullmatch(text):
        if landmark:=TERMS.get(m[2].lower()):
            return "在"+landmark+"处"+TERMS["turn "+m[1].lower()]+m[3]
    if m:=_CLOSED.fullmatch(text):
        if place:=TERMS.get(m[1].lower()):
            return place+"正在维修，暂时关闭"+m[2]


def _commerce(text):
    if m:=_DISPATCH.fullmatch(text):
        when="付款确认后，" if "payment" in text.casefold() else ""
        action={"packed":"打包发货","manufactured":"生产并发货","produced":"生产并发货",
                "made":"制作并发货","":"发货"}[(m[1] or "").lower()]
        partner=re.sub(r"(?i)\b(?:warehouse|seller|store|shop)\b",
                       lambda mo:TERMS.get(mo[0].lower(),mo[0]),m[2])
        return when+"商品由"+partner+action+m[3]
    if m:=_DAYS.fullmatch(text):
        n=m[1].strip()
        days=(n+("个工作日" if m[2] else "天")) if re.search(r"\d",n) else "所示天数"
        subject=m[3] or "平台"
        if days=="所示天数":
            return "预计发货天数从"+subject+"确认收款之日算起"+m[4]
        return subject+"确认收款后，预计"+days+"内发货"+m[4]
    if m:=_ANON.fullmatch(text):
        return "通过"+re.sub(r"(?i) or ","或",m[1])+"寄送的商品将匿名配送"+m[2]
    if m:=_DOWNLOAD.fullmatch(text):
        where=TERMS.get(m[1].lower())
        if where or len(m[1].split())<=4:
            return "付款确认后，可"+("随时" if m[2] else "")+"在「"+(where or m[1])+"」下载商品"+m[3]


def _idiom(text):
    """Patterns where literal machine translation tends to reverse the intent."""
    if m:=re.fullmatch(r"(?i)(?:dear|hello|hi) (?:the )?([\w.-]+(?: [\w.-]+){0,2}) support(?: team)?[,!.]?",text):
        return m[1]+" 支持团队，您好！"
    if m:=re.fullmatch(r"(?i)my (?:([\w.-]+) )?account (?:email|e-mail)(?: address)? is (.+?)\.?",text):
        if CONTACT.fullmatch(m[2]):
            return "我的"+((m[1]+" ") if m[1] else "")+"账户邮箱是"+m[2]+"。"
    if text.lower().startswith(("follow the signs ","turn left ","turn right ","take the ")) or "closed for repairs" in text.lower():
        if route:=_directions(text):
            return route
    if any(c.isdigit() for c in text):
        if timed:=_counter(text):
            return timed
    if action:=_command(text):
        return action
    order = _ORDER.fullmatch(text)
    if order and (" " in text or text.endswith("!")):
        obj=order[1].lower()
        if obj=="the usual":
            return "照老样子来一份"+order[2]
        amount=_ORDERS[obj]
        if "bottle of" in text.lower():
            amount="瓶"+amount[1:]
        if order[2]=="?":
            return "能给我来"+amount+"吗？"
        return "麻烦给我来"+amount+order[2]
    action=_COUNTED.fullmatch(text)
    if action:
        return _VERBS[action[1].lower()]+action[2]+_OBJECTS[action[3].lower()]+action[4]
    ship=re.fullmatch(r"(?i)(?:usually )?ships? within (.+?) (?:business )?days?([.!]?)",text)
    if ship:
        unit="个工作日" if "business " in text.lower() else "天"
        return ship[1]+unit+"内发货"+ship[2]
    if re.search(r"(?i)ship|dispatch|payment|deliver",text):
        return _commerce(text)
    if re.fullmatch(r"(?i)(?:reply(?:ing)? to|in reply to) @?[\w.-]+",text):
        return "回复 "+text.rsplit(" ",1)[1]
    if _SOCIAL_ACTIONS.match(text) and all(
            part.lower() in TERMS for part in _SOCIAL_ACTIONS.findall(text)) and not re.search(
                "[a-zA-Z]",_SOCIAL_ACTIONS.sub("",text)):
        return _SOCIAL_ACTIONS.sub(lambda item:TERMS[item[0].lower()],text.replace(" ","\u00a0"))
    return None


def _term(text: str) -> str | None:
    if not _ENGLISH.search(text) or len(text.strip()) == 1 or _UNIT.fullmatch(text.strip()):
        return text
    key = " ".join(text.casefold().replace("’", "'").split())
    if key in TERMS:
        return text.replace(text.strip(), TERMS[key])
    idiom=_idiom(text.strip())
    if idiom:
        return text.replace(text.strip(),idiom)
    if re.fullmatch(_BRACKET, text.strip(), re.I):
        return text
    left, word, right = _EDGE.match(text).groups()
    match = TERMS.get(" ".join(word.casefold().replace("’", "'").split()))
    if match:
        return left + match + right
    return None


def _label(text: str) -> str | None:
    direct = _term(text)
    if direct is not None:
        return direct
    shortcut = _SHORTCUT.fullmatch(text)
    if shortcut and (action := _term(shortcut[2])):
        return shortcut[1] + action
    control = _WITH_KEY.fullmatch(text)
    if control and (action := TERMS.get(control[1].casefold())):
        return "使用 " + control[2] + " " + action + control[3]
    reward = _REWARD.fullmatch(text)
    if reward:
        return "获得" + reward[1] + TERMS[reward[2].lower()] + reward[3]
    parts = _LABEL.split(text)
    if len(parts) == 1:
        return None
    for i in range(0, len(parts), 2):
        translated = _term(parts[i])
        if translated is None:
            return None
        parts[i] = translated
    return "".join(parts)


def _plan(text: str) -> list[tuple[str, str | None]]:
    """Only pairs with a missing translation need neural inference."""
    name,role,body=split_speaker(text)
    if name or role:
        return [("",speaker_prefix(name,role)), *_plan(body)]
    direct = _label(text)
    if direct is not None:
        return [(text, direct)]
    parts = []

    def add_sentence(value):
        # Keep the last sentence subject to the same clause boundaries as
        # every earlier one. A single long URL or identifier is indivisible.
        while len(value)>300:
            cut=max(value.rfind(x,0,300) for x in (", ","; "," — "," and "," but "," because "," while "))
            if cut<100:
                cut=value.rfind(" ",0,300)
            if cut<=0:
                cut=value.find(" ",300)
            if cut<0:
                parts.append((value,value))
                return
            cut+=1
            first,value=value[:cut],value[cut:]
            parts.append((first,first if CONTACT.fullmatch(first.strip()) else _label(first)))
        if value:
            parts.append((value,value if CONTACT.fullmatch(value.strip()) else _label(value)))

    def add_phrase(phrase: str) -> None:
        if not phrase:
            return
        label, colon, rest = phrase.partition(":")
        if colon and label.strip().lower() in TERMS and not rest.startswith("//"):
            parts.append((label + colon, TERMS[label.strip().lower()] + "："))
            phrase = rest
        # Decode separate sentences in parallel, preserving punctuation. Keep
        # names with their titles, and bound unusually long OCR transcripts.
        previous = 0
        for boundary in _BREAK.finditer(phrase):
            part = phrase[previous:boundary.start()]
            if _ABBREVIATION.search(part):
                continue
            add_sentence(part)
            previous = boundary.end()
        add_sentence(phrase[previous:])

    start = 0
    contacts=[m.span() for m in CONTACT.finditer(text)] if "@" in text or "://" in text or "www." in text else ()
    for match in _PROMPT.finditer(text):
        if any(a<match.end() and b>match.start() for a,b in contacts):
            continue
        add_phrase(text[start:match.start()])
        raw = match.group()
        literal = _ACTION[match[1].lower()] + " " + match[2] if match[1] else raw
        parts.append((raw, literal))
        start = match.end()
    add_phrase(text[start:])
    return parts


def _safe_fragments(source):
    chunks=[]
    def add(value):
        for part in re.split(r"([,;]| (?=and |but |while ))",value):
            if part:
                chunks.append((part,_term(part)))
    pos=0
    for lo,hi,literal in literal_parts(source,shield=True):
        add(source[pos:lo])
        chunks.append((source[lo:hi],literal))
        pos=hi
    add(source[pos:])
    return chunks


def _finish(source: str, tokens: list[str], aliases=None) -> str:
    output = "".join(tokens).replace("▁", " ").strip()
    output = re.sub(r"\s+([。,，!?！？.])", r"\1", output)
    output = _LOOP.sub(r"\1", output).strip(" ,，")
    output = re.sub(r"(?<=\d) (?=\d{3}\b)", "", output)
    if aliases:
        output=restore(output,aliases)
    output=exact_values(source,output)
    if not output or (len(source.split())>=4 and not re.search(_CJK,output)):
        return ""
    end = _TRAILING.search(source)
    output = _TRAILING.sub("", output)
    return (output + (end.group() if end else "")) or source


def _polish(text: str) -> str:
    if not re.search(_CJK, text):
        return text
    text = re.sub(rf"(?<={_CJK}) (?={_CJK})", "", text)
    text = re.sub(rf"(?<={_CJK})\.(?!\.)", "。", text)
    text = re.sub(r'(?<=[)」”"])\.(?=[\u3400-\u9fff]|$)',"。",text)
    text = re.sub(r"(?<!\.)\.$", "。", text)
    literals=[]
    def save(m):
        literals.append(m[0])
        return "\uf001"+str(len(literals)-1)+"\uf002"
    text=CONTACT.sub(save,text)
    text = re.sub(r"(?<!\d)[,:]|[,:](?!\d)|[?!;]",
                  lambda m: m.group().translate(_PUNCTUATION), text)
    text = re.sub(r" *([，。！？：；]) *", r"\1", text)
    text = text.replace("购买史","购买记录").replace("客栈管理员","旅店老板")
    if literals:
        text=re.sub("\uf001([0-9]+)\uf002",lambda m:literals[int(m[1])],text)
    return text.replace("\u00a0"," ")


def _alignment(source_tokens,answer_tokens,attention,prefix_length):
    """Collect high-confidence word pairs from the existing decoder pass."""
    if not attention or len(attention)!=len(answer_tokens):
        return {}
    positions=[]
    words=[]
    for token in source_tokens:
        if not words or token.startswith("▁"):
            words.append("")
        words[-1]+=token.lstrip("▁")
        positions.append(len(words)-1)
    words=[w.strip(".,?!:';()[]\"").casefold() for w in words]
    pieces={}
    for token,weights in zip(answer_tokens[prefix_length:],attention[prefix_length:]):
        value=token.strip("▁ ")
        if not weights or not re.search(_CJK,value) or value in ("的","了","在","着","把","得","地","被","来","是"):
            continue
        index=max(range(len(weights)),key=weights.__getitem__)
        if index>=len(positions) or weights[index]<.64:
            continue
        word=words[positions[index]]
        if len(word)<3 or words.count(word)>1 or word in ("objective","dialogue","the","and","with","for","that"):
            continue
        pieces.setdefault(word,[]).append(value)
    return {w:"".join(parts) for w,parts in pieces.items() if len(parts)<=5}


def _batches(phrases,live,early=True):
    """Give a window switch an early cancellation point, then favour throughput.

    Joining or splitting the model's individual sentences would change their
    context. Only move batch boundaries between original requests.
    """
    if not phrases:
        return
    if not live or sum(map(len,phrases))<=520:
        yield phrases
        return
    first=0
    while first<len(phrases):
        # A preceding foreground caption already gave the user time to
        # switch. Keep subsequent calls large enough for INT8 vectorization.
        budget=150 if not first and early else 640
        end=first+1
        size=len(phrases[first])
        while end<len(phrases) and size+len(phrases[end])<=budget:
            size+=len(phrases[end])
            end+=1
        # Avoid a costly decoder call just for one short tail sentence.
        if budget>150 and end==len(phrases)-1 and len(phrases[end])<=130:
            end+=1
        yield phrases[first:end]
        first=end


class Translator:
    """Use one model worker. Cache reads never wait for model inference."""

    model_dir = MODEL
    reverse = False

    def __init__(self,*,busy=False,defer=False) -> None:
        self._cache: OrderedDict[str, str] = OrderedDict()
        self._phrases: OrderedDict[str, str] = OrderedDict()
        self._words: OrderedDict[str,dict] = OrderedDict()
        self._cache_lock = threading.Lock()
        self._worker = threading.Lock()
        self._tokenizer = sentencepiece.SentencePieceProcessor(
            model_proto=(self.model_dir / "sentencepiece.model").read_bytes()
        )
        self.threads=0
        self._model=None
        if not defer:
            self.set_pressure(busy)

    def release_weights(self):
        """Keep dictionary and phrase hits available after the panel has been idle."""
        with self._worker:
            self._model=None
            self.threads=0

    def set_pressure(self, busy):
        """Only the translation worker changes engines. Keep both caches hot."""
        count=1 if busy else min(4,max(1,(os.cpu_count() or 4)//3))
        if count==self.threads:
            return
        with self._worker:
            # Keep the current engine if allocation fails. Do not retain two
            # copies between calls, particularly on a memory-constrained PC.
            self._model=ctranslate2.Translator(
                str(self.model_dir / "model"), device="cpu", compute_type="int8" if "int8" in ctranslate2.get_supported_compute_types("cpu") else "auto",
                inter_threads=1, intra_threads=count,
            )
            self.threads=count

    def lookup(self, text: str) -> str | None:
        with self._cache_lock:
            cached = self._cache.get(text)
            if cached is not None:
                self._cache.move_to_end(text)
                return cached
        plan = _plan(text)
        with self._cache_lock:
            pieces = [value if value is not None else self._phrases.get(raw.strip())
                      for raw,value in plan]
        if any(value is None for value in pieces):
            return None
        return _polish("".join(pieces))

    def _infer(self, phrases: list[str], *, align=False, shield=False) -> dict[str, str]:
        if not phrases:
            return {}
        # Context steers the compact model away from literal UI commands in
        # conversation. Preserve unusual product names with round-trip tokens.
        inputs, prefixes, replacements = [], [], []
        for phrase in phrases:
            if phrase.isupper() and len(phrase) > 3:
                phrase = phrase.capitalize()
            # In this model "sunset" often turns into sunrise, and "travel to"
            # into tourism. Use equivalent English terms for game objectives.
            phrase = re.sub(r"(?i)^travel to\b", "Go to", phrase)
            phrase = re.sub(r"(?i)\b(at|before|after|until|by) sunset\b", r"\1 sundown", phrase)
            phrase=re.sub(r"(?i)\b(requests?|events?|visits?) fell between\b",r"\1 occurred between",phrase)
            phrase=re.sub(r"(?i)\b(computer|device|phone) was of (during|throughout)\b",
                          r"\1 was off \2",phrase)
            phrase,aliases=protect(phrase,shield)
            phrase = re.sub(r"(?i)^(.+?) as soon as payment is confirmed([.!]?)$",
                            r"Once payment is confirmed, \1\2",phrase)
            if len(phrase)>84 and not phrase.endswith("?"):
                inputs.append(phrase)
                prefixes.append([])
            elif _TALK.search(phrase) or phrase.endswith("?"):
                inputs.append("Dialogue: "+phrase)
                prefixes.append(["▁","对话",":"])
            else:
                inputs.append("Objective: "+phrase)
                prefixes.append(["▁","目标",":"])
            replacements.append(aliases)
        encoded = self._tokenizer.encode(inputs, out_type=str, num_threads=1)
        results = self._model.translate_batch(
            encoded, target_prefix=prefixes, beam_size=2, length_penalty=0.7,
            disable_unk=True, no_repeat_ngram_size=4,return_attention=align,
            max_batch_size=16, max_decoding_length=max(24, 2 * max(map(len, encoded)) + 8),
        )
        translated={}
        alignment={}
        for raw,alias,result,prefix,tokens in zip(phrases,replacements,results,prefixes,encoded):
            ans=_finish(raw,result.hypotheses[0][len(prefix):],alias)
            if align and result.attention:
                alignment[raw]=_alignment(tokens,result.hypotheses[0],result.attention[0],len(prefix))
            if re.search(r"(?i)\b(?:find|bring|get|collect|need|use)\b.{0,18}\bkeys?\b",raw):
                ans=re.sub("关键[字词]","钥匙",ans)
            translated[raw]=_game_terms(raw,polish_domain(raw,ans))
        if alignment:
            with self._cache_lock:
                self._words.update(alignment)
                while len(self._words)>320:
                    self._words.popitem(last=False)
        return translated

    def decorate(self,source,face):
        if not face.emphasis:
            return face
        keys=[raw.strip() for raw,val in _plan(source) if val is None]
        with self._cache_lock:
            matches={word:value for k in keys for word,value in self._words.get(k,{}).items()}
        return replace(face,emphasis=tuple(replace(mark,target=matches.get(mark.source.casefold(),""))
                                           for mark in face.emphasis))

    def translate(self, texts: list[str], *, align=False) -> list[str]:
        return self.translate_live(texts,align=align,current=None)

    def _remember(self,phrases):
        with self._cache_lock:
            self._phrases.update(phrases)
            while len(self._phrases)>_CACHE_LIMIT:
                self._phrases.popitem(last=False)

    def translate_live(self, texts: list[str], *, align=False, current, early=True) -> list[str] | None:
        """Abort obsolete work between model calls, never publish half a paragraph."""
        if not texts:
            return []
        with self._worker:
            ready = {x: self.lookup(x) for x in dict.fromkeys(texts)}
            plans = {x: _plan(x) for x in ready if ready[x] is None}
            pending = dict.fromkeys(s.strip() for p in plans.values() for s, v in p if v is None)
            with self._cache_lock:
                answers = {s:self._phrases[s] for s in pending if s in self._phrases}
            missing=[s for s in pending if s not in answers]
            for group in _batches(missing,current is not None,early):
                if current and not current():
                    return None
                result=self._infer(group,align=True) if align else self._infer(group)
                answers.update(result)
                # Only fully validated phrases are safe to share with a new
                # scene. Empty responses still need the literal repair pass.
                self._remember({s:v for s,v in result.items() if v})
            # Preserve the whole sentence on a failed numeric check. Only split
            # at protected literal boundaries if even the shielded pass fails.
            failed=[s for s,v in answers.items() if not v]
            for group in _batches(failed,current is not None):
                if current and not current():
                    return None
                answers.update(self._infer(group,shield=True))
            retry = {s:_safe_fragments(s) for s,v in answers.items() if not v}
            if retry:
                extra = dict.fromkeys(x.strip() for pieces in retry.values() for x,v in pieces if v is None)
                fragments={}
                for group in _batches(list(extra),current is not None):
                    if current and not current():
                        return None
                    fragments.update(self._infer(group))
                for source, pieces in retry.items():
                    answers[source] = "".join(
                        value if value is not None else fragments.get(x.strip()) or x for x,value in pieces
                    )
            if failed:
                self._remember({s:answers[s] for s in failed if answers[s]})
            if current and not current():
                return None
            for text, plan in plans.items():
                ready[text] = _polish("".join(
                    value if value is not None else phrase.replace(phrase.strip(), answers[phrase.strip()])
                    for phrase, value in plan
                ))
            with self._cache_lock:
                self._cache.update(ready)
                while len(self._cache) > _CACHE_LIMIT:
                    self._cache.popitem(last=False)
            return [ready[x] for x in texts]
