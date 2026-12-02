from cartcharge.battery_schemas.contracts import Edition, alias_entries
from cartcharge.battery_schemas.service import head
from cartcharge.trip_requirements.service import prepare
from cartcharge.primitives import Problem, RequestFrame
from tests import Workspace


class FollowUpWorkspace(Workspace):
    def frame(self, query, *, follows=None, facts=None, request='turn', at=None):
        message = {'request': request, 'query': query, 'at': self.at if at is None else at}
        if follows is not None:
            message['follows'] = follows
        if facts is not None:
            message['facts'] = facts
        return RequestFrame.read(message, self.reader)

    def terms(self, frame, aliases, context=None):
        edition = Edition(number=4, stamp='valid', aliases=alias_entries(aliases))
        return prepare(frame, edition, context)


class TestFollowUpFacts(FollowUpWorkspace):
    BASE = {'allow_floor': True, 'connector': 'mag', 'distance_km': 2.0,
            'max_age': 240, 'reserve_percent': 12.0}

    def test_partial_fact_change_keeps_connector_and_floor(self):
        # 只改目标里程：前单的接口(connector)与保底余电(allow_floor/reserve)继续生效。
        context = {'edition': 1, 'question': '找 小跑车', 'facts': self.BASE,
                   'positive': ('科教', '小车'), 'excluded': ()}
        frame = self.frame('还有呢', follows='q1', facts={'distance_km': 4.0})
        result = self.terms(frame, [{'term': '小跑车', 'target': '科教 小车'}], context)
        self.assertEqual(result.facts['distance_km'], 4.0)
        self.assertEqual(result.facts['connector'], 'mag')
        self.assertEqual(result.facts['allow_floor'], True)
        self.assertEqual(result.facts['reserve_percent'], 12.0)
        self.assertEqual(result.facts['max_age'], 240)

    def test_facts_without_follow_up_are_not_inherited(self):
        frame = self.frame('找 小跑车', facts={'distance_km': 4.0})
        result = self.terms(frame, [{'term': '小跑车', 'target': '科教 小车'}])
        self.assertNotIn('connector', result.facts)

    def test_inline_connector_on_follow_up_overrides_parent(self):
        context = {'edition': 1, 'question': '找 小跑车', 'facts': self.BASE,
                   'positive': ('科教', '小车'), 'excluded': ()}
        frame = self.frame('还有呢 接口=plug', follows='q1')
        result = self.terms(frame, [{'term': '小跑车', 'target': '科教 小车'}], context)
        self.assertEqual(result.facts['connector'], 'plug')

    def test_conflicting_inherited_fact_is_rejected(self):
        context = {'edition': 1, 'question': '找 小跑车', 'facts': self.BASE,
                   'positive': ('科教', '小车'), 'excluded': ()}
        frame = self.frame('找 小跑车 接口=plug', follows='q1', facts={'connector': 'mag'})
        with self.assertRaisesRegex(Problem, 'CONFLICTING_INLINE_CONNECTOR'):
            self.terms(frame, [{'term': '小跑车', 'target': '科教 小车'}], context)


class TestFollowUpExclusions(FollowUpWorkspace):
    def test_new_exclusion_blocks_parent_search_term(self):
        # 新排除的车型即使命中前单搜索词，也不能进入新车位表。
        context = {'edition': 1, 'question': '找 小跑车', 'facts': TestFollowUpFacts.BASE,
                   'positive': ('科教', '小车'), 'excluded': ()}
        frame = self.frame('还有呢 -长轴', follows='q1')
        result = self.terms(frame, [{'term': '小跑车', 'target': '科教 小车'}], context)
        self.assertIn('长轴', result.excluded)
        # 前单的正向找车线索仍然保留
        self.assertIn('科教', result.positive)
        self.assertIn('小车', result.positive)

    def test_parent_exclusions_remain_in_force(self):
        context = {'edition': 1, 'question': '找 小跑车 -长轴', 'facts': TestFollowUpFacts.BASE,
                   'positive': ('科教', '小车'), 'excluded': ('长轴',)}
        frame = self.frame('还有呢', follows='q1')
        result = self.terms(frame, [{'term': '小跑车', 'target': '科教 小车'}], context)
        self.assertIn('长轴', result.excluded)

    def test_excluded_alias_hit_is_removed_from_recall(self):
        self.install_catalog()
        first = self.desk.lookup({**self.case['normal'], 'request': 'base-turn'}, self.reader)
        self.assertTrue(first['rows'])
        excluded_term = self.case['feed']['rows'][0]['tags'][0]
        follow = self.desk.lookup(
            {**self.case['normal'], 'request': 'narrow-turn', 'query': f'还有呢 -{excluded_term}',
             'follows': 'base-turn'}, self.reader)
        self.assertEqual(follow['rows'], [])
        self.assertEqual(follow['metrics']['considered'], 0)


class TestStaleDictionary(FollowUpWorkspace):
    def test_expired_alias_meaning_does_not_recall_or_rank(self):
        # 词典更新后，失效的旧词义（窗口已关闭）不得再影响召回和排位。
        aliases = [{'term': '小跑车', 'target': '旧款车', 'until': self.at}]
        frame = self.frame('找 小跑车')
        result = self.terms(frame, aliases)
        self.assertNotIn('旧款车', result.positive)
        self.assertEqual(result.rewrites, ())

    def test_alias_republished_with_new_meaning_uses_only_new_meaning(self):
        aliases = [{'term': '小跑车', 'target': '复核 小车', 'from': self.at, 'priority': 7}]
        frame = self.frame('找 小跑车')
        result = self.terms(frame, aliases)
        self.assertEqual(result.positive, ('复核', '小车'))


class TestAliasDrift(FollowUpWorkspace):
    def test_followup_keeps_parent_anchor_when_alias_drifts(self):
        # 续问没重提俗称，而俗称现在指向另一款车：不得套用新词义，沿用前单找车线索。
        parent = {'edition': 1, 'question': '找 小跑车',
                  'facts': TestFollowUpFacts.BASE,
                  'positive': ('科教', '小车'), 'excluded': ()}
        drifted = [{'term': '小跑车', 'target': '复核 新车', 'priority': 9}]
        frame = self.frame('还有呢', follows='q1')
        result = self.terms(frame, drifted, parent)
        self.assertTrue(result.carried)
        self.assertEqual(result.positive, ('科教', '小车'))
        self.assertNotIn('复核', result.positive)
        self.assertNotIn('新车', result.positive)

    def test_restated_alias_uses_current_meaning(self):
        # 续问里重新写了俗称，则按当前词典解释（新词义生效）。
        parent = {'edition': 1, 'question': '找 小跑车',
                  'facts': TestFollowUpFacts.BASE,
                  'positive': ('科教', '小车'), 'excluded': ()}
        drifted = [{'term': '小跑车', 'target': '复核 新车', 'priority': 9}]
        frame = self.frame('找 小跑车', follows='q1')
        result = self.terms(frame, drifted, parent)
        self.assertEqual(result.positive, ('复核', '新车'))
        self.assertFalse(result.carried)

    def test_end_to_end_drift_keeps_original_recall_after_republish(self):
        self.install_catalog()
        self.install_observations()
        base = self.desk.lookup({**self.case['normal'], 'request': 'first-look'}, self.reader)
        baseline_keys = [row['key'] for row in base['rows']]
        self.assertTrue(baseline_keys)
        # 发布一版把俗称改指另一款车（新词义在当前目录没有对应文档）。
        self.desk.release({'expected': 1, 'aliases': [
            {'term': '小跑车', 'target': '不存在的异域车型', 'priority': 9}]})
        with self.desk.store.transaction() as tx:
            edition = head(tx)
        follow = self.desk.lookup(
            {**self.case['normal'], 'request': 'second-look', 'query': '还有呢',
             'follows': 'first-look'}, self.reader)
        # 沿用前单线索，原召回不丢，排位线索不失真。
        self.assertEqual([row['key'] for row in follow['rows']], baseline_keys)
        self.assertTrue(follow['query']['follows_context'])
        self.assertEqual(edition.number, 2)
