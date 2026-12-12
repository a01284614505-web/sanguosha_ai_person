"""预设影响牌风，自定义描述只供聊天使用。局内关系按当前桌的公开记录重建，不写进长期档案。"""
from dataclasses import dataclass
import secrets

from .seats import seat_of
from .mode_registry import identity_name


@dataclass(frozen=True)
class Persona:
    voice: str
    preference: str
    initiative: float
    fallback: str


PERSONAS = {
    "tease": Persona("损友。对熟人嘴欠，自己吃亏也敢拿自己开涮。别人真急了就收住，帮忙还要嘴硬。",
                     "愿意用小代价试探对方底牌", .14, "点我干嘛，想我了？"),
    "dry": Persona("冷幽默。听得仔细，说得很省。爱把对方刚才用过的一个词原样还回去，笑点留给别人发现。",
                   "留住反制，等对方先表态", -.14, "听着呢。"),
    "warm": Persona("护短。谁替你解过围你记得很清楚。有人被围攻时给个台阶，担心就直说，生气时反而话少。",
                    "优先替脆弱的同伴留后手", .04, "在呢，怎么啦？"),
    "fox": Persona("滑头。被人看穿也承认一半，顺势套他一句。爱谈小交易，诱人先亮态度，偶尔故意让人误会你在帮谁。",
                   "用可进可退的行动隐藏立场", .08, "你先说说，你猜我怎么想的？"),
    "bold": Persona("直球。想要什么当面开口，敢当众打赌，赌错了认得也快。被激时越紧张越爱逞强。",
                    "抓住稍纵即逝的进攻机会", .16, "叫我啊？来，直说。"),
    "sleuth": Persona("爱挑刺。特别记得别人答应过什么。只抓一个说漏嘴的细节追问，被问倒就干脆改口，别审讯全桌。",
                      "优先验证最能改变判断的疑点", -.05, "嗯？哪件事？"),
    "broker": Persona("会圆场。看得出谁在赌气，常顺着玩笑给两边找个便宜都能占的办法。自己被坑就开始讨价还价。",
                      "争取短期合作，避免同时树敌", .10, "行，你说，我听着。"),
    "quiet": Persona("慢热。平常不抢话，别人帮过你，隔好一阵也会提起那个细节。真到紧要处会突然说句很直接的话。",
                     "隐藏实力，把关键资源留到最后", -.18, "嗯，我在。"),
}


NEUTRAL = Persona("", "", 0, "嗯，你说。")


def configure_persona(config, incoming, *, draw=True):
    """仅在切入随机时抽签，结果跟随本局存档，不消耗牌堆随机序列。"""
    key = normalize_persona(incoming.get("persona"))
    if key != "random" or not draw:
        config.pop("_persona_draw", None)
    elif config.get("persona") != "random" or config.get("_persona_draw") not in PERSONAS:
        config["_persona_draw"] = secrets.choice(tuple(PERSONAS))
    config["persona"] = key
    description = incoming.get("persona_text")
    config["persona_text"] = " ".join(description.split())[:160] if key == "custom" and isinstance(description, str) else ""


def normalize_persona(value):
    return value if isinstance(value, str) and value in (*PERSONAS, "random", "none", "custom") else "auto"


def persona_for(player):
    key = normalize_persona((player.ai_config or {}).get("persona"))
    if key == "auto":
        key = tuple(PERSONAS)[(player.id - 1) % len(PERSONAS)]
    if key == "random":
        key = player.ai_config.get("_persona_draw")
    return PERSONAS.get(key, NEUTRAL)


def decision_style(player):
    if not player.is_ai or not persona_for(player).preference:
        return ""
    return "\n仅当可选行动收益接近时，按你的牌风取舍：" + persona_for(player).preference + "。胜负优先，桌上的承诺也可能是虚张声势。"


def public_context(engine, speaker):
    state = engine.game_state
    board = []
    for p in state.players:
        status = f"{p.hp}血{len(p.hand)}牌" if p.alive else "已阵亡"
        role = identity_name(p.identity) if p.identity_revealed else ""
        name = str(p.name).replace("\n", " ").replace("\r", " ")[:16]
        hero = (p.hero or {}).get("name", "")
        display = name + (f"({hero})" if hero else "")
        display = display.translate(str.maketrans("【】「」", "〔〕『』"))
        board.append(f"{seat_of(state, p.id)}号{display}{role}{status}")
    entries = getattr(getattr(engine, "ledger", None), "entries", ())
    # 最近三件事以外，给与本人有关的两件旧事留位置，优先保留救命之恩。
    older = [e for e in entries[:-3] if speaker.id in (e.source_id, e.target_id) and e.kind != "group"]
    selected = sorted(older, key=lambda e: (e.weight >= 3, e.seq))[-2:] + list(entries[-3:])
    facts = []
    for e in sorted(selected, key=lambda e: e.seq):
        target = f"→{seat_of(state, e.target_id)}号" if e.target_id is not None else ""
        facts.append(f"第{e.round}轮 {seat_of(state, e.source_id)}号{e.label}{target}")
    return "公开桌面：" + "，".join(board) + ("\n公开往来（节选）：" + "；".join(facts) if facts else "")
