"""Git change selection is only metadata; never run code from a checkout."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import git_changes


class GitChangeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='atlas-git-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / 'project'
        self.root.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.root / 'src').mkdir()
        (self.root / 'src/book.py').write_text('def booking():\n    pass\n')
        (self.root / 'README.md').write_text('fixture')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.base = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args):
        p = subprocess.run(['git', '-C', str(self.root), *args], capture_output=True, text=True, check=True)
        return p.stdout

    def test_modified_added_deleted_rename_and_ignored_scope(self):
        (self.root / 'src/book.py').write_text('def booking():\n    return 2\n')
        (self.root / 'src/new.py').write_text('def added(): pass\n')
        (self.root / 'src/renamed.py').write_text('def moved(): pass\n')
        (self.root / 'other.py').write_text('def outside(): pass\n')
        (self.root / 'README.md').write_text('other')
        self.git('add', '.')
        self.git('commit', '-qm', 'changed')
        result = git_changes.changes(self.root, f'{self.base}..HEAD', ['src'], {'.py'})
        self.assertEqual({item['path'] for item in result['files']}, {'src/book.py', 'src/new.py', 'src/renamed.py'})
        self.assertEqual(result['base'], self.base)
        self.assertGreater(result['excluded_count'], 0)
        self.assertEqual(result['selection'], 'committed_diff')
        self.git('mv', 'src/book.py', 'src/moved.py')
        self.git('commit', '-qm', 'rename')
        renamed = git_changes.changes(self.root, 'HEAD~1..HEAD', ['src'], {'.py'})
        self.assertEqual({x['path'] for x in renamed['files']}, {'src/book.py', 'src/moved.py'})
        self.assertEqual({x['status'] for x in renamed['files']}, {'renamed_from', 'renamed_to'})

    def test_uncommitted_edits_are_not_joined_to_a_commit_diff(self):
        (self.root / 'src/book.py').write_text('def changed_uncommitted(): pass\n')
        with self.assertRaisesRegex(ValueError, 'selected source differs'):
            git_changes.changes(self.root, f'{self.base}..HEAD', ['src'], {'.py'})

    def test_invalid_revisions_and_missing_repo_are_rejected(self):
        for expr in ('--version..HEAD', 'HEAD', 'HEAD...HEAD', 'HEAD..--output=foo', 'HEAD..HEAD:evil', 'HEAD..HEAD\nother'):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                git_changes.changes(self.root, expr, ['src'], {'.py'})
        with self.assertRaises(ValueError):
            git_changes.changes(self.root, 'unknown-revision..HEAD', ['src'], {'.py'})
        empty = Path(self.tmp.name) / 'empty'
        empty.mkdir()
        with self.assertRaises(ValueError):
            git_changes.changes(empty, 'HEAD..HEAD', ['src'], {'.py'})

    def test_filters_protected_and_outside_paths_without_reporting_them(self):
        (self.root / 'src/credentials').mkdir()
        (self.root / 'src/credentials/key.py').write_text('secret_synthetic = 1')
        (self.root / 'src/.hidden.py').write_text('pass')
        (self.root / 'outside.py').write_text('pass')
        self.git('add', '.')
        self.git('commit', '-qm', 'unsafe names')
        result = git_changes.changes(self.root, f'{self.base}..HEAD', ['src'], {'.py'})
        self.assertEqual(result['files'], [])
        self.assertEqual(result['excluded_count'], 3)
        self.assertNotIn('key.py', str(result))

    def test_git_configuration_cannot_execute_a_local_fsmonitor(self):
        marker = Path(self.tmp.name) / 'unexpected-execution'
        self.git('config', 'core.fsmonitor', 'touch ' + str(marker))
        self.git('config', 'diff.external', 'touch ' + str(marker))
        result = git_changes.changes(self.root, f'{self.base}..HEAD', ['src'], {'.py'})
        self.assertEqual(result['files'], [])
        self.assertFalse(marker.exists(), 'read-only Git inspection must not run repo hooks or external diff programs')

    def test_ignored_source_directory_is_not_a_clean_committed_checkout(self):
        (self.root / '.gitignore').write_text('src/scratch/\n')
        self.git('add', '.gitignore')
        self.git('commit', '-qm', 'ignore scratch')
        (self.root / 'src/scratch').mkdir()
        (self.root / 'src/scratch/probe.py').write_text('def ignored_source(): pass\n')
        with self.assertRaisesRegex(ValueError, 'selected source differs'):
            git_changes.changes(self.root, f'{self.base}..HEAD', ['src'], {'.py'})

    def test_qualified_role_source_scope_keeps_eligible_changed_paths(self):
        package = self.root / 'apps/patient'
        (package / 'src').mkdir(parents=True)
        (package / 'pubspec.yaml').write_text('name: patient\n')
        (package / 'src/view.py').write_text('def view(): pass\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'role source')
        result = git_changes.changes(self.root, f'{self.base}..HEAD', ['apps/patient/src'], {'.py'})
        self.assertEqual(result['files'], [{'path':'apps/patient/src/view.py','status':'added'}])

    def test_assume_unchanged_cannot_hide_uncommitted_source_bytes(self):
        self.git('update-index', '--assume-unchanged', 'src/book.py')
        (self.root / 'src/book.py').write_text('def local_only():\n    pass\n')
        with self.assertRaisesRegex(ValueError, 'selected source differs'):
            git_changes.changes(self.root, f'{self.base}..HEAD', ['src'], {'.py'})

    def test_git_clean_filter_is_not_invoked_while_verifying_bytes(self):
        attrs = self.root / 'src/.gitattributes'
        attrs.write_text('*.py filter=reviewer\n')
        self.git('add', 'src/.gitattributes')
        self.git('commit', '-qm', 'attributes fixture')
        marker = Path(self.tmp.name) / 'filter-was-run'
        self.git('config', 'filter.reviewer.clean', f'touch {marker}; cat')
        (self.root / 'src/book.py').write_text('def changed():\n    pass\n')
        with self.assertRaisesRegex(ValueError, 'selected source differs'):
            git_changes.changes(self.root, f'{self.base}..HEAD', ['src'], {'.py'})
        self.assertFalse(marker.exists(), 'Git clean filters must not run during a read-only query')

    def test_sha256_git_object_format_compares_committed_blobs(self):
        repo=Path(self.tmp.name)/'sha256-repo'
        repo.mkdir(); (repo/'src').mkdir()
        (repo/'src/book.py').write_text('def first():\n    pass\n')
        def git(*args):
            return subprocess.run(['git','-C',str(repo),*args],capture_output=True,text=True,
                                  check=True).stdout.strip()
        try:
            git('init','-q','--object-format=sha256')
        except subprocess.CalledProcessError:
            self.skipTest('installed Git does not support SHA-256 repositories')
        git('config','user.name','Fixture'); git('config','user.email','fixture@example.invalid')
        git('add','.'); git('commit','-qm','base'); base=git('rev-parse','HEAD')
        (repo/'src/book.py').write_text('def second():\n    pass\n')
        git('add','.'); git('commit','-qm','second')
        result=git_changes.changes(repo,base+'..HEAD',['src'],{'.py'})
        self.assertEqual(result['files'],[{'path':'src/book.py','status':'modified'}])


if __name__ == '__main__':
    unittest.main()
