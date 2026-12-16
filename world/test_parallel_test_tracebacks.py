import pickle
import sys

from django.test import SimpleTestCase
from django.test.runner import RemoteTestResult


def _round_trip_remote_event(test, record_result, exception):
    result = RemoteTestResult()
    try:
        raise exception
    except Exception:
        record_result(result, test, sys.exc_info())
    return pickle.loads(pickle.dumps(result.events))


class ParallelTestErrorTracebackTests(SimpleTestCase):
    def test_remote_error_event_preserves_exception_and_traceback(self):
        events = _round_trip_remote_event(
            self,
            lambda result, test, error: result.addError(test, error),
            StopIteration("parallel worker fixture failure"),
        )
        self.assertEqual(events[0][0], "addError")
        error = events[0][-1]
        self.assertIs(error[0], StopIteration)
        self.assertEqual(str(error[1]), "parallel worker fixture failure")
        self.assertIsNotNone(error[2])


class ParallelTestFailureTracebackTests(SimpleTestCase):
    def test_remote_failure_event_preserves_exception_and_traceback(self):
        events = _round_trip_remote_event(
            self,
            lambda result, test, error: result.addFailure(test, error),
            AssertionError("parallel worker assertion failure"),
        )
        self.assertEqual(events[0][0], "addFailure")
        error = events[0][-1]
        self.assertIs(error[0], AssertionError)
        self.assertEqual(str(error[1]), "parallel worker assertion failure")
        self.assertIsNotNone(error[2])
