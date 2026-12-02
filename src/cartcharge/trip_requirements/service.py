import re

from .contracts import SearchTerms
from .rewrite import expand, extract_focus, merge_followup_facts, signed_terms
from ..primitives import Problem, key


CARRY_QUESTIONS = frozenset(('', '呢', '那这个呢', '还有呢', '同前', '同一项', 'what about it'))
NEGATION = re.compile(r'(?<!\S)(?:[-!]|排除:)[^；;,，、\s]+')
INLINE_FOCUS = re.compile(r'(?<!\S)接口=(?:[^，；、,;\s]+)')


def core_question(question):
    """剥掉排除片段与内联接驳器后，判断续问是否真正重述了搜索词。"""
    stripped = INLINE_FOCUS.sub(' ', NEGATION.sub(' ', question))
    return ' '.join(stripped.split()).casefold()


class QueryTurn:
    def __init__(self, incoming, published):
        self.frame = incoming
        self.edition = published
        self.question = incoming.question
        self.referenced = False
        self.context = None
        self.inherited_facts = {}
        self.parent_positive = ()
        self.parent_excluded = ()
        self.turn_modifiers = ''

    def resume(self, conversation):
        if self.frame.follows == self.frame.request:
            raise Problem('SELF_REFERENCE', 'follows', 409)
        if not conversation:
            raise Problem('UNKNOWN_PREVIOUS_REQUEST', 'follows', 404)
        if conversation['edition'] > self.edition.number:
            raise Problem('FOLLOW_UP_EDITION_MISMATCH', 'follows', 409)
        self.context = conversation
        self.inherited_facts = conversation.get('facts') or {}
        self.parent_positive = tuple(conversation.get('positive') or ())
        self.parent_excluded = tuple(conversation.get('excluded') or ())
        if core_question(self.question) in CARRY_QUESTIONS:
            self.referenced = True
            # 保留本回合附加的排除/接口修饰，再把核心问句换成前单问题。
            modifiers = (*NEGATION.findall(self.frame.question), *INLINE_FOCUS.findall(self.frame.question))
            self.turn_modifiers = ' '.join(modifiers)
            self.question = conversation['question']

    def resolve(self):
        if not self.question:
            raise Problem('EMPTY_SEARCH', 'query')
        body = self.question if not self.turn_modifiers else f'{self.question} {self.turn_modifiers}'
        # 内联接驳器只与本回合显式事实比对；继承自前单的接口允许被覆盖。
        raw, inline_hints = extract_focus(body, dict(self.frame.facts))
        if self.context:
            # 续问显式给出的事实优先；未给出的字段从前单继承（接口、保底余电等）。
            facts = merge_followup_facts(inline_hints, self.inherited_facts)
        else:
            facts = inline_hints
        where = key(facts.get('locale', 'any'), 'locale')
        searchable, evidence = expand(raw, self.edition.aliases, where, self.frame.at)
        positive, blocked = signed_terms(searchable)
        carried_exclusions = self.parent_excluded
        if self.context:
            blocked = tuple(dict.fromkeys((*blocked, *self.parent_excluded)))
        anchors = ()
        if self.referenced and self.parent_positive:
            # 续问没有重述搜索词：词典里的俗称可能已改指另一款车，此时不能套用
            # 新词义，而应沿用前单已经锚定的找车线索，避免找错车型并保持排位线索。
            # 本回合并未重述正向词，新出现的只可能是排除词，需在锚定词条上继续生效。
            anchors = positive
            positive = tuple(term for term in self.parent_positive if term not in blocked)
            searchable = ' '.join(positive)
            evidence = ()
        return SearchTerms(self.edition.number, self.edition.stamp, self.question, searchable,
                           positive, blocked, evidence, self.referenced, facts,
                           anchors, carried_exclusions)


def prepare(frame, edition, previous=None):
    turn = QueryTurn(frame, edition)
    if frame.follows:
        turn.resume(previous)
    return turn.resolve()
