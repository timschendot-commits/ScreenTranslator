"""Chinese OCR filtering and short local labels, independent of the model."""
from __future__ import annotations

import re
from functools import lru_cache
from .language import TERMS, CONTACT

HAN = re.compile(r"[\u3400-\u9fff]")
_END = re.compile(r"[。？！!?]+$")
_TRADITIONAL = str.maketrans(
    "開關遊戲繼續讀檔儲設選項畫質聲樂顯語輸鍵盤滑標體確認離棄刪選擇單傳戰鬥擊裝備圖發現個還點級獲領獎勵時鐘間剩幣錢數據購買賣風動務進產製顏對話網頁載還區簡變換歡歡請鎖創書達標題龍臨險難敵滿藥劑歸與為馬從無這萬體開啟幫體寶餘躍長衝潛鑰費預會盡貨檢敗",
    "开关游戏继续读档储设选项画质声乐显语输键盘滑标体确认离弃删选择单传战斗击装备图发现个还点级获领奖励时钟间剩币钱数据购买卖风动务进产制颜对话网页载还区简变换欢欢请锁创书达标题龙临险难敌满药剂归与为马从无这万体开启帮体宝余跃长冲潜钥费预会尽货检败"
)

# Prefer short menu labels and commands over a literal reverse dictionary.
_LABELS = {}
for _key, _value in TERMS.items():
    if re.fullmatch(r"[a-z]+(?: [a-z]+){0,3}", _key) and re.fullmatch(r"[\u3400-\u9fff]{2,10}", _value):
        _LABELS.setdefault(_value, _key.capitalize())
_LABELS.update({
    "是":"Yes", "否":"No", "好":"OK", "确定":"OK", "确认":"Confirm", "取消":"Cancel",
    "返回":"Back", "关闭":"Close", "打开":"Open", "开启":"On", "退出":"Exit",
    "继续":"Continue", "恢复":"Resume", "暂停":"Pause", "重新开始":"Restart",
    "新游戏":"New game", "开始游戏":"Start game", "游戏开始":"Start game",
    "继续游戏":"Resume game", "加载游戏":"Load game", "读取游戏":"Load game",
    "载入游戏":"Load game", "读取存档":"Load save", "保存游戏":"Save game", "存档":"Save",
    "存储":"Save", "读档":"Load", "保存":"Save", "快速保存":"Quick save", "快速存档":"Quick save",
    "快速读档":"Quick load", "保存文件":"Save file", "进入下一关":"Enter the next level", "自动保存":"Autosave", "返回主菜单":"Back to main menu",
    "返回标题画面":"Return to title screen", "退出游戏":"Quit game", "退出到桌面":"Quit to desktop",
    "主菜单":"Main menu", "设置":"Settings", "游戏设置":"Game settings", "选项":"Options",
    "画面设置":"Graphics", "画质":"Graphics quality", "图像":"Graphics", "音量":"Volume",
    "音乐":"Music", "音效":"Sound effects", "语言":"Language", "简体中文":"Simplified Chinese",
    "繁体中文":"Traditional Chinese", "英语":"English", "英文":"English", "中文":"Chinese",
    "全屏":"Fullscreen", "窗口化":"Windowed", "无边框":"Borderless", "应用":"Apply",
    "按键设置":"Key bindings", "自定义快捷键":"Customize shortcuts", "重置":"Reset", "重试":"Retry",
    "恢复默认":"Restore defaults", "恢复默认设置":"Restore defaults", "下一页":"Next page",
    "上一页":"Previous page", "下一步":"Next", "上一步":"Back", "跳过":"Skip", "跳跃":"Jump",
    "互动":"Interact", "交互":"Interact", "拾取":"Pick up", "查看":"View", "使用":"Use",
    "攻击":"Attack", "闪避":"Dodge", "防御":"Defense", "生命值":"HP", "生命":"Health",
    "法力值":"MP", "体力":"Stamina", "耐力":"Stamina", "经验值":"XP", "经验":"XP",
    "等级":"Level", "装备":"Equipment", "物品":"Items", "背包":"Inventory", "物品栏":"Inventory",
    "打开背包":"Open inventory", "地图":"Map", "打开地图":"Open map", "世界地图":"World map",
    "宝箱":"Chest", "打开宝箱":"Open chest", "打开门":"Open door", "开门":"Open door",
    "任务":"Quests", "任务进度":"Quest progress", "任务目标":"Objective", "任务日志":"Quest log",
    "任务完成":"Quest complete", "任务失败":"Quest failed", "主线任务":"Main quest",
    "支线任务":"Side quest", "任务奖励":"Quest rewards", "奖励":"Rewards", "领取":"Claim",
    "剩余时间":"Time left", "时间剩余":"Time left", "剩余":"Remaining", "金币":"Gold",
    "金钱":"Money", "数量":"Quantity", "价格":"Price", "购买":"Buy", "出售":"Sell",
    "合成":"Craft", "制作":"Craft", "升级":"Upgrade", "解锁":"Unlock", "已解锁":"Unlocked",
    "新手教程":"Tutorial", "技能":"Skills", "好友":"Friends", "邀请":"Invite", "联机":"Multiplayer",
    "搜索":"Search", "首页":"Home", "发送":"Send", "删除":"Delete", "下载":"Download",
    "上传":"Upload", "链接":"Link", "复制":"Copy", "复制链接":"Copy link", "粘贴":"Paste",
    "编辑":"Edit", "收藏":"Save", "登录":"Sign in", "注册":"Sign up", "退出登录":"Sign out",
    "帮助":"Help", "回复":"Reply", "点赞":"Like", "分享":"Share", "举报":"Report", "评论":"Comments",
    "关注":"Follow", "展开":"Show more", "收起":"Show less", "加载中":"Loading", "加载中…":"Loading…",
    "谢谢":"Thank you", "你好":"Hello", "再见":"Goodbye", "小心":"Watch out", "不要":"Don't",
    "加速":"Speed up","冲刺":"Sprint","奔跑":"Run","蹲下":"Crouch","潜行":"Sneak",
    "蓄力":"Charge","瞄准":"Aim","装弹":"Reload","换弹":"Reload","装填":"Reload",
    "与宝箱互动":"Interact with the chest","与宝箱交互":"Interact with the chest",
    "与商人交谈":"Talk to the merchant","拾取物品":"Pick up the item","打开物品栏":"Open inventory",
    "长按确认":"Hold to confirm","长按跳过":"Hold to skip","长按继续":"Hold to continue",
    "击败敌人":"Enemies defeated","已击败敌人":"Enemies defeated","已收集":"Collected",
    "存档成功":"Game saved","游戏已保存":"Game saved","保存成功":"Saved",
    "存档失败":"Failed to save game","正在保存":"Saving","自动保存中":"Autosaving",
    "背包已满":"Inventory full","你的背包已满":"Your inventory is full",
    "不能在战斗中使用此道具":"You can't use this item in combat",
    "战斗中无法使用此物品":"You can't use this item in combat",
    "你还不能装备这件武器":"You can't equip this weapon yet",
    "你想放弃更改吗":"Discard your changes","确认放弃更改吗":"Discard your changes",
    "确认退出游戏吗":"Quit the game","确定要退出游戏吗":"Quit the game",
    "游戏进度已保存":"Game progress saved","正在加载，请稍候…":"Loading, please wait…",
})
_VALUE = re.compile(r"(.{1,10}?)\s*([:：]?)\s*([+\-−]?\s*\d+(?:[.,:/-]\d+)*(?:\s*/\s*\d+)?%?)")
_PROMPT = re.compile(r"(?:请)?(按下|按住|长按|轻按|松开|按)\s*"
                     r"(\[?[A-Za-z0-9]+(?:\s*\+\s*[A-Za-z0-9]+)*\]?|空格|回车|鼠标左|鼠标右)"
                     r"\s*键?\s*(?:以|来)?(.+)")
_KEYS = {"空格":"Space", "回车":"Enter", "鼠标左":"LMB", "鼠标右":"RMB"}
_VERBS = {"按住":"Hold", "长按":"Hold", "松开":"Release", "轻按":"Tap"}
_TRADE = re.compile(r"(?:确认|确定要?)?(购买|买入|出售|卖出)\s*([\d,]+)\s*(?:件|个|瓶|把|颗|枚)?"
                    r"(物品|道具|药水|武器|宝石|钥匙)\s*[,，]\s*(获得|得到|花费|消耗)\s*"
                    r"([\d,]+)\s*(?:枚|颗)?(金币|宝石)")
_ITEMS = {"物品":"item","道具":"item","药水":"potion","武器":"weapon","宝石":"gem","钥匙":"key"}


def _count(amount, noun):
    return amount+" "+noun+("" if amount=="1" else "s")


@lru_cache(maxsize=4096)
def clean_chinese(value):
    # Pixel-stroked 図/图 and 續/续 are often read as similarly shaped
    # ideographs. Correct only the menu compounds, never arbitrary names.
    value=re.sub(r"^(打开|打開|世界|区域|查看|小)?地[園囷困圃圖図](?=$|[。！？:：])",
                 r"\1地图",value)
    value=re.sub(r"^继[卖读](?=游戏|冒险|旅程|$)","继续",value)
    value=re.sub(r"^逗回(?=主菜单|游戏|标题画面|桌面|大厅)","返回",value)
    value = value.replace("　", " ").replace("｜", "|").replace("：", ":").strip()
    value = re.sub(r"(?<=\d)\s*([:./])\s*(?=\d)",r"\1",value)
    value = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff，。！？、])","",value)
    return re.sub(r"\s+", " ", value)


@lru_cache(maxsize=4096)
def label(value):
    s = clean_chinese(value).translate(_TRADITIONAL)
    s=s.replace("档案","文件")
    stem = _END.sub("",s)
    suffix = s[len(stem):].translate(str.maketrans("。？！",".?!"))
    if stem in _LABELS:
        return _LABELS[stem]+suffix
    if m := _TRADE.fullmatch(stem):
        purchase=m[1] in ("购买","买入")
        if purchase==(m[4] in ("花费","消耗")):
            items=_count(m[2],_ITEMS[m[3]])
            price=_count(m[5],"gold coin" if m[6]=="金币" else "gem")
            return ("Buy " if purchase else "Sell ")+items+" for "+price+suffix
    if m := _VALUE.fullmatch(stem):
        if m[1] in _LABELS:
            return _LABELS[m[1]]+(": " if m[2] else " ")+m[3].strip()+suffix
    if m := _PROMPT.fullmatch(stem):
        verb,key,action = m.groups()
        if action in _LABELS:
            key = _KEYS.get(key,key)
            target = {"打开宝箱":"Open the chest", "打开地图":"Open the map", "开门":"Open the door",
                      "打开背包":"Open your inventory", "保存文件":"Save the file",
                      "快速保存":"Quicksave", "快速读档":"Quickload"}.get(action,_LABELS[action])
            return f"{_VERBS.get(verb,'Press')} {key} to {target[0].lower()+target[1:]}{suffix}"
    return None


@lru_cache(maxsize=4096)
def meaningful_chinese(value):
    if not HAN.search(value) or re.search(r"[\u3040-\u30ff\uac00-\ud7a3\ufffd]", value):
        return False
    if label(value):
        return True
    text = CONTACT.sub("",value)
    characters = HAN.findall(text)
    if len(characters)<2 or len(set(characters))<2:
        return False
    if re.fullmatch(r"[\s\d年月日时時分秒星期周天点前后毫公米千克兆万亿萬億一二三四五六七八九十百零:/.,%+\-]+",text):
        return False
    if re.match(r"^[#@][\w.-]+$", text):
        return False
    # Reject noise around otherwise unrelated Latin identifiers.
    return len(characters)>=4 or len(text)<26 or len(characters)*5>=len(text)


def useful_english(source, result):
    if not result or not re.search("[A-Za-z]{2}",result) or HAN.search(result):
        return False
    if re.search(r"[\ue000-\uf8ff\ufffd]|\b([a-z]{2,})(?: \1){3,}\b", result, re.I):
        return False
    return result.casefold()!=source.casefold()
