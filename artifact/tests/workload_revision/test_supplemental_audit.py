import unittest
from importlib import import_module


class SupplementalAuditTests(unittest.TestCase):
    def audit(self, rows):
        module = import_module('pact_artifact.data.benchmark.concurrent_swe.workload_revision.supplemental_audit')
        base = 'a' * 40
        nodes = {t: {'repository_id': 'r', 'base_commit_full': base, 'target_files': f}
                 for t, f in [('a', ['f']), ('b', ['f']), ('c', ['g'])]}
        return module.audit_rows(rows, nodes, {'r': base})

    def row(self, **kw):
        return {'repository_id': 'r', 'base_commit_full': 'a' * 40,
                'task_ids': ['a', 'b', 'c'], 'N': 3, 'delta': 2/3,
                'source': 'fixture', 'source_row': 0, **kw}

    def test_dedup_and_exact_boundary(self):
        episodes, ledger = self.audit([self.row(), self.row(task_ids=['c', 'b', 'a'])])
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0]['tier'], 'HIGH')
        self.assertEqual(episodes[0]['q'], 1)
        self.assertEqual([r['status'] for r in ledger], ['VALID', 'DUPLICATE_VALID'])

    def test_stale_wrong_base_and_unknown_task_rejected(self):
        episodes, ledger = self.audit([self.row(delta=0), self.row(base_commit_full='b'*40),
                                      self.row(task_ids=['a', 'b', 'missing'])])
        self.assertEqual(episodes, [])
        self.assertTrue(all(r['status'] == 'INVALID' for r in ledger))


if __name__ == '__main__':
    unittest.main()
