import io
import json
import subprocess
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from tbook import github, lean, requests


class GitHubReadTest(unittest.TestCase):
    def test_actions_retries_after_core_quota_reset(self):
        commands = [
            subprocess.CompletedProcess([], 1, '', 'API rate limit exceeded (HTTP 403)'),
            subprocess.CompletedProcess([], 0, json.dumps({'resources': {'core': {'remaining': 0, 'reset': 110}}}), ''),
            subprocess.CompletedProcess([], 0, '[[]]', ''),
        ]
        with (patch.dict(github.os.environ, {'GITHUB_ACTIONS': 'true'}),
              patch.object(github.time, 'time', return_value=100),
              patch.object(github.time, 'sleep') as sleep,
              patch.object(github.subprocess, 'run', side_effect=commands) as run):
            self.assertEqual(github.read_json('repos/owner/repo/releases', paginate=True), [[]])
        sleep.assert_called_once_with(12)
        self.assertEqual(run.call_args_list[0].args, run.call_args_list[-1].args)

    def test_pages_lookup_can_wait_for_a_reset_outside_the_default_window(self):
        limited = subprocess.CompletedProcess([], 1, '', 'API rate limit exceeded (HTTP 403)')
        quota = subprocess.CompletedProcess([], 0, json.dumps({'resources': {'core': {'remaining': 0, 'reset': 1300}}}), '')
        success = subprocess.CompletedProcess([], 0, '[]', '')
        endpoint = 'repos/owner/repo/deployments'
        with (patch.dict(github.os.environ, {'GITHUB_ACTIONS': 'true'}),
              patch.object(github.time, 'time', return_value=1000),
              patch.object(github.time, 'sleep') as sleep,
              patch.object(github.subprocess, 'run', side_effect=[limited, quota, limited, quota, success])):
            with self.assertRaises(subprocess.CalledProcessError):
                github.read_json(endpoint)
            sleep.assert_not_called()
            self.assertEqual(github.read_json(endpoint, max_rate_limit_wait=3605), [])
            sleep.assert_called_once_with(302)

    def test_other_forbidden_responses_do_not_retry(self):
        failure = subprocess.CompletedProcess([], 1, '', 'Resource not accessible (HTTP 403)')
        with (patch.dict(github.os.environ, {'GITHUB_ACTIONS': 'true'}),
              patch.object(github.time, 'sleep') as sleep,
              patch.object(github.subprocess, 'run', return_value=failure) as run):
            with self.assertRaises(subprocess.CalledProcessError):
                github.read_json('repos/owner/repo/deployments')
        sleep.assert_not_called()
        self.assertEqual(run.call_count, 1)


class EvidenceRequestsTest(unittest.TestCase):
    def limited(self, url, status, **headers):
        return HTTPError(url, status, "limited", headers, io.BytesIO(b'{"message":"limited"}'))

    def test_registry_retries_token_after_reset(self):
        url = "https://api.github.com/repos/the-omega-institute/trureturing-requests/issues/12"
        errors = [self.limited(url, 429), self.limited(url, 403, **{
            "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "109", "Retry-After": "2",
        })]
        with (patch.dict(github.os.environ, {"GITHUB_ACTIONS": "true", "GH_TOKEN": "ci-token"}),
              patch.object(github.time, "time", return_value=100),
              patch.object(github.time, "sleep") as sleep,
              patch("urllib.request.urlopen", side_effect=[*errors, io.BytesIO(b'{"number":12}')]) as read):
            self.assertEqual(requests._api("/issues/12"), {"number": 12})
        sleep.assert_called_once_with(10)
        self.assertEqual([call.args[0].full_url for call in read.call_args_list], [url] * 3)
        self.assertEqual([call.args[0].get_header("Authorization") for call in read.call_args_list],
                         [None, "Bearer ci-token", "Bearer ci-token"])

    def test_branch_tip_survives_one_retry_and_needs_no_compare(self):
        commit = "a" * 40
        path = "repos/org/proofs/branches/dev"
        class Response(io.BytesIO):
            status = 200
        branch = Response(json.dumps({"name":"dev", "commit":{"sha":commit}}).encode())
        with (patch.dict(github.os.environ, {"GITHUB_ACTIONS": "true"}),
              patch.object(github.time, "sleep") as sleep,
              patch("urllib.request.urlopen", side_effect=[self.limited(path, 429, **{"Retry-After": "4"}), branch]) as read):
            self.assertIs(lean.github_branch_contains("org/proofs", "dev", commit).on_branch, True)
        sleep.assert_called_once_with(4)
        self.assertEqual([c.args[0].full_url for c in read.call_args_list],
                         ["https://api.github.com/" + path] * 2)

    def test_permission_denial_and_out_of_budget_reset_propagate(self):
        for headers in ({}, {"Retry-After":"bad"}, {"X-RateLimit-Remaining":"0","X-RateLimit-Reset":"9999"}):
            failure = self.limited("https://api.github.com/example", 403, **headers)
            with (self.subTest(headers=headers), patch.dict(github.os.environ, {"GITHUB_ACTIONS": "true"}),
                  patch.object(github.time, "time", return_value=100), patch.object(github.time, "sleep") as sleep,
                  patch("urllib.request.urlopen", side_effect=failure) as read):
                code, _, message = lean.github_api("example")
                self.assertEqual((code, message), (403, "HTTP 403 limited"))
                self.assertEqual(read.call_count, 1)
                sleep.assert_not_called()
