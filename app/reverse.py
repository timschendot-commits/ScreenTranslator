"""Local Chinese → English. Keep one inference worker for both directions."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import re

from .chinese import HAN, clean_chinese, label, useful_english
from .language import MODEL, CONTACT
from .literals import restore, _ALIASES
from .translation import Translator, _CACHE_LIMIT

# Protect entire tokens so that 03:40, Ctrl+F1 and v1.2.3 aren't reinterpreted.
_LITERAL = re.compile(CONTACT.pattern.replace("(?ai)", "(?ai:") + ")" +
    r"|\[[A-Za-z0-9+ _-]{1,24}\]|(?:Ctrl|Alt|Shift|Cmd|Win|Super)(?:\s*\+\s*[A-Za-z0-9]+)+"
    r"|[A-Za-z][A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*"
    r"|[+\-−$¥€]?\d+(?:[.,:/\-]\d+)*%?|[A-Za-z]", re.I | re.ASCII)
_NUM = re.compile(r"\d+(?:[.,:/\-]\d+)*%?")
_END = re.compile(r'(?<=[。？！；])(?=[^”」』】])|(?<=[!?])(?=\s|[\u3400-\u9fff])|(?<=[。？！!?][”」』])')
_BAD = re.compile(r"\b(\w+(?: \w+){1,4})\b(?:[ ,]+\1\b){2,}",re.I)


def _tokenize(text):
    """Prefer complete sentences. Bound uninterrupted text for the compact model."""
    for sentence in _END.split(text):
        sentence=sentence.strip()
        while len(sentence)>100:
            k=max(sentence.rfind(c,30,97) for c in "，,、；;：: ")
            end=k+1 if k>=30 else 96
            # A URL may be longer than a full line of prose.
            for m in _LITERAL.finditer(sentence):
                if m.start()<end<m.end():
                    end=m.start() if m.start()>12 else m.end()
                    break
            yield sentence[:end].strip()
            sentence=sentence[end:].strip()
        if sentence:
            yield sentence


def _protect(text):
    aliases={}
    tags=iter(code for code in _ALIASES if code not in text.upper())
    def literal(m):
        if m[0].isdecimal():
            return m[0]
        tag=next(tags,None)
        if not tag:
            return m[0]
        aliases[tag]=m[0]
        return " "+tag+" "
    return re.sub(" +"," ",_LITERAL.sub(literal,text)).strip(),aliases


def _english(tokens,aliases,source):
    value="".join(tokens).replace("▁"," ").replace("<unk>","").strip()
    value=re.sub(r"\s+([,.?!;:])",r"\1",value)
    value=re.sub(r"([\[(]) +",r"\1",value)
    value=re.sub(r" +([\])])",r"\1",value)
    value=re.sub(r"\b([A-Za-z]+) ' (s|m|d|re|ve|ll|t)\b",r"\1'\2",value)
    value=restore(value,aliases).strip()
    if not useful_english(source,value) or _BAD.search(value):
        return ""
    numbers=Counter(_NUM.findall(source))
    if numbers:
        # The model writes small counts in words even when the HUD uses digits.
        words="zero one two three four five six seven eight nine ten eleven twelve".split()
        for n in numbers-Counter(_NUM.findall(value)):
            if n in {str(i) for i in range(len(words))}:
                value=re.sub(r"\b"+words[int(n)]+r"\b",n,value,count=1,flags=re.I)
    if numbers!=Counter(_NUM.findall(value)) and _NUM.search(source):
        return ""
    for m in _LITERAL.finditer(source):
        if not m[0].isdigit() and m[0] not in value:
            return ""
    if source.endswith(("。","！","？")) and value[-1] not in ".!?:;…\"')":
        value+={"。":".","！":"!","？":"?"}[source[-1]]
    return value


@lru_cache(maxsize=2048)
def _plan(text):
    text=clean_chinese(text)
    direct=label(text)
    if direct:
        return ((text,direct),)
    return tuple((part,label(part) if HAN.search(part) else part) for part in _tokenize(text))


class ReverseTranslator(Translator):
    model_dir=MODEL.parent/"translation-en"
    reverse=True

    def lookup(self,text):
        with self._cache_lock:
            if text in self._cache:
                self._cache.move_to_end(text)
                return self._cache[text]
            pieces=[target or self._phrases.get(src) for src,target in _plan(text)]
        return None if any(p is None for p in pieces) else " ".join(pieces)

    def decorate(self,source,face):
        return face

    def _infer(self,phrases,*,shield=True):
        prepared=[_protect(s) if shield else (s,{}) for s in phrases]
        tokens=self._tokenizer.encode([s for s,_ in prepared],out_type=str,num_threads=1)
        results=self._model.translate_batch(tokens, beam_size=2, disable_unk=True,
                       length_penalty=.85,no_repeat_ngram_size=4,
                       max_decoding_length=max(32,3*max(map(len,tokens))+12))
        return {s:_english(result.hypotheses[0],aliases,s)
                for s,(_,aliases),result in zip(phrases,prepared,results,strict=True)}

    def _recover(self,raw,current):
        # If the model dropped a literal, restore it at the original boundary.
        # Never guess a replacement number from the other words.
        pieces=[]
        start=0
        for m in _LITERAL.finditer(raw):
            if start<m.start():
                pieces.append(raw[start:m.start()].strip())
            pieces.append(m[0])
            start=m.end()
        pieces.append(raw[start:].strip())
        names={s:label(s) for s in pieces if HAN.search(s)}
        missing=[s for s,v in names.items() if v is None]
        if missing and (not current or current()):
            names.update(self._infer(missing,shield=False))
        if not names or not all(names.values()):
            return ""
        joined=" ".join(names.get(s,s) for s in pieces if s)
        return re.sub(r" +([。！？，])",r"\1",joined).translate(str.maketrans("。！？，",".!?,"))

    def translate_live(self,texts,*,align=False,current,early=True):
        if not texts:
            return []
        with self._worker:
            plans={s:_plan(s) for s in dict.fromkeys(texts)}
            sources=dict.fromkeys(x for plan in plans.values() for x,v in plan if v is None)
            with self._cache_lock:
                answers={s:self._phrases[s] for s in sources if s in self._phrases}
            pending=[s for s in sources if s not in answers]
            while pending:
                if current and not current():
                    return None
                count=1 if early and current and len(pending[0])>40 else 4
                group,pending=pending[:count],pending[count:]
                result=self._infer(group)
                failed=[s for s,v in result.items() if not v and _LITERAL.search(s)]
                if failed and (not current or current()):
                    result.update(self._infer(failed,shield=False))
                for s in failed:
                    if current and not current():
                        return None
                    if not result[s]:
                        result[s]=self._recover(s,current)
                answers.update(result)
                self._remember({s:v for s,v in result.items() if v})
                early=False
            if current and not current():
                return None
            ready={}
            for text,plan in plans.items():
                parts=[target or answers.get(raw,"") for raw,target in plan]
                # Don't silently lose a sentence from a long paragraph.
                ready[text]=" ".join(parts) if all(parts) else ""
            with self._cache_lock:
                self._cache.update(ready)
                while len(self._cache)>_CACHE_LIMIT:
                    self._cache.popitem(last=False)
            return [ready[x] for x in texts]
