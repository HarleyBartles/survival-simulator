"""Evaluator-only relational MySQL state store for the timing spike.

The current relational rows are authoritative. JSON columns contain validated
variable domain details on individual entities and periodic replay checkpoints,
never a competing live whole-world snapshot.
"""

import json
from collections import defaultdict
from time import perf_counter


_JSON_FIELDS = {
    'pending_observations', 'knowledge', 'known_locations', 'known_room_locations',
    'known_connections', 'known_person_locations', 'known_offerings',
    'offering_observations', 'relationships', 'activity',
}
_STATE_TABLES = {
    'timing_eval_location': (('run_id', 'location_id'),
                             ('location_id', 'ordinal', 'kind', 'floor', 'name', 'payload_json')),
    'timing_eval_connection': (('run_id', 'ordinal'),
                               ('ordinal', 'from_location', 'to_location', 'payload_json')),
    'timing_eval_person': (('run_id', 'person_id'),
                           ('person_id', 'ordinal', 'role', 'age', 'gender', 'location_id', 'health',
                            'infection_status', 'payload_json')),
    'timing_eval_activity': (('run_id', 'person_id'),
                             ('person_id', 'kind', 'status', 'started_at', 'ends_at',
                              'owner_id', 'target_id', 'payload_json')),
    'timing_eval_relationship': (('run_id', 'owner_id', 'ordinal'),
                                 ('owner_id', 'ordinal', 'other_id', 'kind', 'trust',
                                  'importance', 'payload_json')),
    'timing_eval_person_fact': (('run_id', 'owner_id', 'fact_kind', 'item_key'),
                                ('owner_id', 'fact_kind', 'item_key', 'ordinal',
                                 'container_kind', 'source_event_id', 'observed_at',
                                 'subject_id', 'payload_json')),
    'timing_eval_scheduled_work': (('run_id', 'work_id'),
                                   ('work_id', 'due_at', 'kind', 'subject_id', 'sequence_no',
                                    'status', 'cancelled', 'causal_id', 'version_token', 'payload_json')),
    'timing_eval_task': (('run_id', 'task_id'),
                         ('task_id', 'ordinal', 'status', 'owner_id', 'due_at', 'review_at',
                          'progress_seconds', 'room_id', 'payload_json')),
}

_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS timing_eval_run (
        run_id VARCHAR(64) PRIMARY KEY, snapshot_version INT NOT NULL,
        sim_time BIGINT NOT NULL, seed BIGINT NOT NULL, event_sequence BIGINT NOT NULL,
        schedule_sequence BIGINT NOT NULL, entity_version BIGINT NOT NULL,
        lease_owner VARCHAR(64) NOT NULL, lease_token VARCHAR(64) NOT NULL,
        random_state_json JSON NOT NULL, aux_json JSON NOT NULL
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS timing_eval_boundary (
        run_id VARCHAR(64) NOT NULL, sequence_no BIGINT NOT NULL,
        sim_time BIGINT NOT NULL, run_version BIGINT NOT NULL,
        status VARCHAR(24) NOT NULL, request_count INT NOT NULL, work_json JSON NULL,
        PRIMARY KEY (run_id, sequence_no), KEY ix_eval_boundary_status (run_id, status)
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS timing_eval_decision (
        run_id VARCHAR(64) NOT NULL, boundary_sequence BIGINT NOT NULL,
        person_id VARCHAR(64) NOT NULL, ordinal INT NOT NULL, status VARCHAR(24) NOT NULL,
        reason_json JSON NOT NULL, request_json JSON NOT NULL, answer_json JSON NULL,
        PRIMARY KEY (run_id, boundary_sequence, person_id),
        KEY ix_eval_decision_status (run_id, boundary_sequence, status)
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS timing_eval_event (
        run_id VARCHAR(64) NOT NULL, sequence_no BIGINT NOT NULL,
        event_id VARCHAR(96) NOT NULL, sim_time BIGINT NOT NULL,
        kind VARCHAR(64) NOT NULL, location_id VARCHAR(64) NULL,
        actors_json JSON NOT NULL, source_id VARCHAR(96) NULL, payload_json JSON NOT NULL,
        PRIMARY KEY (run_id, sequence_no), UNIQUE KEY uq_eval_event_id (run_id, event_id),
        KEY ix_eval_event_time_kind (run_id, sim_time, kind)
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS timing_eval_checkpoint (
        run_id VARCHAR(64) NOT NULL, boundary_sequence BIGINT NOT NULL,
        entity_version BIGINT NOT NULL, state_json JSON NOT NULL,
        PRIMARY KEY (run_id, boundary_sequence)
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS timing_eval_work_queue (
        run_id VARCHAR(64) NOT NULL, work_id VARCHAR(128) NOT NULL,
        due_at BIGINT NOT NULL, phase VARCHAR(32) NOT NULL, phase_rank INT NOT NULL,
        kind VARCHAR(64) NOT NULL, subject_id VARCHAR(64) NULL,
        status VARCHAR(24) NOT NULL, sequence_no BIGINT NOT NULL,
        causal_id VARCHAR(96) NULL, version_token VARCHAR(128) NULL,
        boundary_sequence BIGINT NULL, payload_json JSON NOT NULL,
        PRIMARY KEY (run_id, work_id),
        KEY ix_eval_queue_due (run_id, status, due_at, phase_rank, sequence_no),
        KEY ix_eval_queue_subject (run_id, subject_id, status, due_at)
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS timing_eval_stream (
        run_id VARCHAR(64) NOT NULL, stream_sequence BIGINT NOT NULL,
        record_kind VARCHAR(32) NOT NULL, entity_table VARCHAR(64) NULL,
        entity_key JSON NULL, operation VARCHAR(16) NULL, entity_json JSON NULL,
        payload_json JSON NULL, PRIMARY KEY (run_id, stream_sequence),
        KEY ix_eval_stream_kind (run_id, record_kind, stream_sequence)
    ) ENGINE=InnoDB""",
]


def _json(value):
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False)


def _loads(value):
    if isinstance(value, bytes):
        value = value.decode('utf-8')
    return json.loads(value) if isinstance(value, str) else value


def _state_rows(run_id, state, entity_version, lease_owner, lease_token):
    normalized = {'version', 'time', 'seed', 'event_sequence', 'schedule_sequence',
                  'random_state', 'locations', 'connections', 'people', 'schedule', 'work_tasks'}
    aux = {key: value for key, value in state.items() if key not in normalized}
    rows = {'timing_eval_run': [{
        'run_id': run_id, 'snapshot_version': state['version'], 'sim_time': state['time'],
        'seed': state['seed'], 'event_sequence': state.get('event_sequence', 0),
        'schedule_sequence': state.get('schedule_sequence', 0),
        'entity_version': entity_version, 'lease_owner': lease_owner, 'lease_token': lease_token,
        'random_state_json': _json(state.get('random_state', [])), 'aux_json': _json(aux),
    }]}
    for table in _STATE_TABLES:
        rows[table] = []

    for location_ordinal, (location_id, location) in enumerate(state.get('locations', {}).items()):
        typed = {'id', 'kind', 'floor', 'name'}
        rows['timing_eval_location'].append({
            'run_id': run_id, 'location_id': location_id, 'ordinal': location_ordinal,
            'kind': location.get('kind'),
            'floor': location.get('floor'), 'name': location.get('name'),
            'payload_json': _json({key: value for key, value in location.items() if key not in typed}),
        })
    for ordinal, connection in enumerate(state.get('connections', [])):
        rows['timing_eval_connection'].append({
            'run_id': run_id, 'ordinal': ordinal, 'from_location': connection.get('from'),
            'to_location': connection.get('to'), 'payload_json': _json(connection),
        })
    for person_ordinal, (person_id, person) in enumerate(state.get('people', {}).items()):
        normalized_person = {'id', 'role', 'age', 'gender', 'location', 'health', 'infection', *_JSON_FIELDS}
        shapes = {}
        for key in _JSON_FIELDS:
            if key in person:
                value = person[key]
                if key == 'activity' or key == 'relationships':
                    continue
                shapes[key] = 'dict' if isinstance(value, dict) else 'list'
        payload = {key: value for key, value in person.items() if key not in normalized_person}
        payload['__fact_shapes'] = shapes
        infection = person.get('infection') or {}
        payload['__infection_payload'] = infection
        rows['timing_eval_person'].append({
            'run_id': run_id, 'person_id': person_id, 'ordinal': person_ordinal,
            'role': person.get('role'),
            'age': person.get('age'), 'gender': person.get('gender'),
            'location_id': person.get('location'), 'health': person.get('health'),
            'infection_status': infection.get('status'), 'payload_json': _json(payload),
        })
        activity = person.get('activity')
        activity_fields = {'kind', 'status', 'started_at', 'ends_at', 'owner_id', 'target_id'}
        activity_columns = activity or {}
        rows['timing_eval_activity'].append({
            'run_id': run_id, 'person_id': person_id, 'kind': activity_columns.get('kind'),
            'status': activity_columns.get('status'), 'started_at': activity_columns.get('started_at'),
            'ends_at': activity_columns.get('ends_at'), 'owner_id': activity_columns.get('owner_id'),
            'target_id': activity_columns.get('target_id'), 'payload_json': _json(activity),
        })
        for ordinal, relation in enumerate(person.get('relationships', [])):
            rows['timing_eval_relationship'].append({
                'run_id': run_id, 'owner_id': person_id, 'ordinal': ordinal,
                'other_id': relation.get('person_id', relation.get('other_person_id', relation.get('other_id'))),
                'kind': relation.get('kind', relation.get('type')),
                'trust': relation.get('trust'), 'importance': relation.get('importance'),
                'payload_json': _json(relation),
            })
        for fact_kind in ('pending_observations', 'knowledge', 'known_locations',
                          'known_room_locations', 'known_connections', 'known_person_locations',
                          'known_offerings', 'offering_observations'):
            value = person.get(fact_kind)
            if isinstance(value, dict):
                items = [(str(key), None, item) for key, item in sorted(value.items())]
                container = 'dict'
            elif isinstance(value, list):
                items = [(f'{index:08d}', index, item) for index, item in enumerate(value)]
                container = 'list'
            else:
                continue
            for item_key, ordinal, item in items:
                fields = item if isinstance(item, dict) else {}
                rows['timing_eval_person_fact'].append({
                    'run_id': run_id, 'owner_id': person_id, 'fact_kind': fact_kind,
                    'item_key': item_key, 'ordinal': ordinal, 'container_kind': container,
                    'source_event_id': fields.get('event_id', fields.get('source_id')),
                    'observed_at': fields.get('time', fields.get('observed_at')),
                    'subject_id': fields.get('person_id', fields.get('subject_id')),
                    'payload_json': _json(item),
                })

    for work in state.get('schedule', []):
        payload = work.get('payload') or {}
        status = 'cancelled' if work.get('cancelled') else 'pending'
        if payload.get('activity_id'):
            person = state.get('people', {}).get(work.get('subject')) or {}
            activity = person.get('activity') or {}
            if (activity.get('id') != payload['activity_id']
                    or activity.get('status') in ('cancelled', 'completed', 'arrived',
                                                  'interrupted', 'review_due')
                    or (work.get('kind') == 'activity_end'
                        and work.get('time') != activity.get('ends_at'))):
                status = 'cancelled'
        rows['timing_eval_scheduled_work'].append({
            'run_id': run_id, 'work_id': work['id'], 'due_at': work['time'],
            'kind': work['kind'], 'subject_id': work.get('subject'),
            'sequence_no': work.get('sequence', work.get('id', '').rsplit('-', 1)[-1]),
            'status': status, 'cancelled': status == 'cancelled',
            'causal_id': payload.get('source_event_id', payload.get('cause_id')),
            'version_token': str(payload.get('activity_id', '')),
            'payload_json': _json(work),
        })
    for task_ordinal, (task_id, task) in enumerate(state.get('work_tasks', {}).items()):
        rows['timing_eval_task'].append({
            'run_id': run_id, 'task_id': task_id, 'ordinal': task_ordinal,
            'status': task.get('status'),
            'owner_id': task.get('owner_id'), 'due_at': task.get('due_at'),
            'review_at': task.get('review_at'), 'progress_seconds': task.get('progress_seconds'),
            'room_id': task.get('room_id'), 'payload_json': _json(task),
        })
    return rows


class MySqlStateStore:
    """Small relational store used only by opt-in timing evaluations."""

    def __init__(self, connection, run_id, *, lease_owner='timing-evaluator', lease_token='local',
                 event_stream_enabled=False):
        self.connection = connection
        self.run_id = str(run_id)
        self.lease_owner = lease_owner
        self.lease_token = lease_token
        self._dispatch_transaction_open = False
        self.entity_version = None
        self._stream_sequence = None
        self._pending_stream_records = []
        self.event_stream_enabled = event_stream_enabled
        self.metrics = {'queries': 0, 'query_ms': 0.0, 'rows_read': 0, 'rows_written': 0,
                        'bytes_read': 0, 'bytes_written': 0, 'transactions': 0}

    def _execute(self, sql, params=(), *, fetch=False):
        with self.connection.cursor() as cursor:
            self.metrics['queries'] += 1
            verb = sql.lstrip().split(None, 1)[0].upper() if sql.strip() else ''
            if verb not in ('SELECT', 'EXPLAIN', 'SHOW'):
                self.metrics['bytes_written'] += len(sql.encode()) + len(_json(params).encode())
            started = perf_counter()
            cursor.execute(sql, params)
            self.metrics['query_ms'] += (perf_counter() - started) * 1000
            if fetch:
                rows = cursor.fetchall()
                self.metrics['rows_read'] += len(rows)
                self.metrics['bytes_read'] += sum(len(_json(row).encode()) for row in rows)
                return rows
            self.metrics['rows_written'] += max(cursor.rowcount, 0)
            return cursor.rowcount

    def ensure_schema(self):
        for sql in _SCHEMA:
            self._execute(sql)
        for table, (primary_key, columns) in _STATE_TABLES.items():
            definitions = ['run_id VARCHAR(64) NOT NULL']
            for column in columns:
                nullable = '' if column in primary_key else ' NULL'
                if column in ('ordinal', 'age', 'floor', 'started_at', 'ends_at', 'due_at',
                              'review_at', 'progress_seconds', 'observed_at', 'sequence_no',
                              'phase_rank'):
                    sql_type = f'BIGINT{nullable}'
                elif column in ('trust', 'importance'):
                    sql_type = f'DOUBLE{nullable}'
                elif column in ('cancelled',):
                    sql_type = 'BOOLEAN NOT NULL'
                elif column.endswith('_json'):
                    sql_type = 'JSON NOT NULL'
                else:
                    sql_type = f'VARCHAR(128){nullable}'
                definitions.append(f'{column} {sql_type}')
            pk = ', '.join(primary_key)
            cols = ', '.join(definitions)
            extra = ''
            if table == 'timing_eval_person':
                extra = ', KEY ix_eval_person_role (run_id, role), KEY ix_eval_person_location (run_id, location_id)'
            elif table == 'timing_eval_scheduled_work':
                extra = ', KEY ix_eval_work_due (run_id, due_at, kind), KEY ix_eval_work_subject (run_id, subject_id)'
            elif table == 'timing_eval_relationship':
                extra = ', KEY ix_eval_relation_other (run_id, other_id, kind)'
            elif table == 'timing_eval_person_fact':
                extra = ', KEY ix_eval_fact_owner_time (run_id, owner_id, observed_at), KEY ix_eval_fact_source (run_id, source_event_id)'
            elif table == 'timing_eval_location':
                extra = ', KEY ix_eval_location_kind_floor (run_id, kind, floor)'
            self._execute(f'CREATE TABLE IF NOT EXISTS {table} ({cols}, PRIMARY KEY ({pk}){extra}) ENGINE=InnoDB')

    def _queue_rows(self, state):
        from .work_queue import WorkQueue, _PHASE_ORDER, _can_receive_decision
        from simulation.domain.v4.scheduler import eligible_options_v4
        from simulation.domain.v13.intentions import available_decisions_v13
        queue = WorkQueue.from_snapshot(state)
        rows = []
        for sequence, item in enumerate(queue.pending_items()):
            if item['kind'] == 'decision_wakeup':
                person = state['people'][item['person_id']]
                if (not _can_receive_decision(person, state['time'])
                        or eligible_options_v4(state, item['person_id'],
                                               options_for=available_decisions_v13) is None):
                    continue
            causal_id = item.get('payload', {}).get('source_event_id')
            if item['kind'] == 'decision_wakeup':
                sources = item['payload'].get('reason_sources', [])
                causal_id = next((source.get('source_event_id') for source in sources
                                  if source.get('source_event_id')), None)
            rows.append({
                'run_id': self.run_id, 'work_id': item['key'], 'due_at': item['time'],
                'phase': item['phase'], 'phase_rank': _PHASE_ORDER[item['phase']],
                'kind': item['kind'], 'subject_id': item.get('person_id'),
                'status': 'pending', 'sequence_no': sequence, 'causal_id': causal_id,
                'version_token': str(item.get('payload', {}).get('activity_id',
                                      item['generation'])),
                'boundary_sequence': None, 'payload_json': _json(item),
            })
        return rows

    def _sync_work_queue(self, state, boundary_sequence=None):
        rows = self._queue_rows(state)
        active = {row['work_id']: row for row in rows}
        old = self._execute('SELECT work_id, due_at, status, version_token FROM timing_eval_work_queue WHERE run_id=%s AND status IN (\'pending\', \'claimed\')',
                            (self.run_id,), fetch=True)
        previous = {row['work_id']: row for row in old}
        removed = []
        for row in old:
            if row['work_id'] in active:
                continue
            status = 'handled' if row['due_at'] <= state['time'] else 'cancelled'
            removed.append((status, boundary_sequence, self.run_id, row['work_id']))
        if removed:
            with self.connection.cursor() as cursor:
                self.metrics['queries'] += 1
                self.metrics['bytes_written'] += sum(len(_json(row).encode()) for row in removed)
                cursor.executemany('UPDATE timing_eval_work_queue SET status=%s, boundary_sequence=%s WHERE run_id=%s AND work_id=%s',
                                   removed)
                self.metrics['rows_written'] += max(cursor.rowcount, 0)
        for row in rows:
            current = previous.get(row['work_id'])
            if current:
                if (current['status'] in ('pending', 'claimed')
                        and current['due_at'] == row['due_at']
                        and current['version_token'] == row['version_token']):
                    row['status'] = current['status']
                else:
                    row['status'] = 'pending'
        if rows:
            columns = tuple(rows[0])
            update = ', '.join(f'{column}=VALUES({column})' for column in columns
                               if column not in ('run_id', 'work_id'))
            sql = (f"INSERT INTO timing_eval_work_queue ({', '.join(columns)}) "
                   f"VALUES ({', '.join(['%s'] * len(columns))}) ON DUPLICATE KEY UPDATE {update}")
            values = [tuple(row[column] for column in columns) for row in rows]
            with self.connection.cursor() as cursor:
                self.metrics['queries'] += 1
                self.metrics['bytes_written'] += sum(len(_json(row).encode()) for row in values)
                cursor.executemany(sql, values)
                self.metrics['rows_written'] += max(cursor.rowcount, 0)

    def next_due_work(self):
        rows = self._execute("SELECT MIN(due_at) AS due_at FROM timing_eval_work_queue WHERE run_id=%s AND status='pending'",
                             (self.run_id,), fetch=True)
        return rows[0]['due_at'] if rows else None

    def claim_due_work(self, sequence, due_at):
        rows = self._execute("SELECT work_id, due_at, phase, phase_rank, kind, subject_id, sequence_no, causal_id, version_token, payload_json FROM timing_eval_work_queue WHERE run_id=%s AND status='pending' AND due_at=%s ORDER BY phase_rank, sequence_no, work_id FOR UPDATE",
                             (self.run_id, due_at), fetch=True)
        work = []
        for row in rows:
            self._execute("UPDATE timing_eval_work_queue SET status='claimed', boundary_sequence=%s WHERE run_id=%s AND work_id=%s AND status='pending'",
                          (sequence, self.run_id, row['work_id']))
            row['payload_json'] = _loads(row['payload_json'])
            work.append(row)
        self._execute('UPDATE timing_eval_boundary SET work_json=%s WHERE run_id=%s AND sequence_no=%s',
                      (_json(work), self.run_id, sequence))
        return work

    def begin_sql_dispatch(self, sequence, expected_version, state_after_choices):
        """Stage queue discovery and claim same-time work before local engine handlers run."""
        self.connection.begin()
        self.metrics['transactions'] += 1
        try:
            run = self._execute('SELECT entity_version, lease_owner, lease_token FROM timing_eval_run WHERE run_id=%s FOR UPDATE',
                                (self.run_id,), fetch=True)
            if run:
                self._check_run_fence(run[0])
            if not run or run[0]['entity_version'] != expected_version:
                raise RuntimeError('Run state version changed before work dispatch')
            self._sync_work_queue(state_after_choices, sequence)
            due_at = self.next_due_work()
            due_work = self.claim_due_work(sequence, due_at) if due_at is not None else []
            self._dispatch_transaction_open = True
            return due_at
        except Exception:
            self.connection.rollback()
            raise

    def _entity_records(self, state, entity_version):
        return _state_rows(self.run_id, state, entity_version,
                           self.lease_owner, self.lease_token)

    def _sync_table(self, table, before_rows, after_rows):
        primary_key, columns = _STATE_TABLES[table]
        before = {tuple(row[key] for key in primary_key): row for row in (before_rows or [])}
        after = {tuple(row[key] for key in primary_key): row for row in after_rows}
        removed = set(before) - set(after)
        if removed:
            where = ' AND '.join(f'{key}=%s' for key in primary_key)
            sql = f'DELETE FROM {table} WHERE run_id=%s AND {where}'
            params = [tuple([self.run_id, *key]) for key in sorted(removed)]
            with self.connection.cursor() as cursor:
                self.metrics['queries'] += 1
                self.metrics['bytes_written'] += sum(len(_json(row).encode()) for row in params)
                started = perf_counter()
                cursor.executemany(sql, params)
                self.metrics['query_ms'] += (perf_counter() - started) * 1000
                self.metrics['rows_written'] += max(cursor.rowcount, 0)
        update_columns = [column for column in columns if column not in primary_key]
        if not update_columns:
            return
        changed = [after[key] for key in sorted(after)
                   if key not in before or any(before[key][col] != after[key][col]
                                               for col in columns)]
        if not changed:
            return
        all_columns = ['run_id', *columns]
        placeholders = ', '.join(['%s'] * len(all_columns))
        updates = ', '.join(f'{col}=VALUES({col})' for col in update_columns)
        sql = (f"INSERT INTO {table} ({', '.join(all_columns)}) VALUES ({placeholders}) "
               f'ON DUPLICATE KEY UPDATE {updates}')
        values = [tuple([self.run_id, *(row[column] for column in columns)]) for row in changed]
        with self.connection.cursor() as cursor:
            self.metrics['queries'] += 1
            self.metrics['bytes_written'] += sum(len(_json(row).encode()) for row in values)
            started = perf_counter()
            cursor.executemany(sql, values)
            self.metrics['query_ms'] += (perf_counter() - started) * 1000
            self.metrics['rows_written'] += max(cursor.rowcount, 0)

    def _sync_state(self, before_state, after_state, entity_version):
        before = self._entity_records(before_state, entity_version - 1) if before_state else {}
        after = self._entity_records(after_state, entity_version)
        for table in _STATE_TABLES:
            self._sync_table(table, before.get(table), after[table])
        # The run control row is versioned in the same transaction as every entity delta.
        run_row = after['timing_eval_run'][0]
        columns = tuple(run_row)
        if before_state is None:
            sql = f"INSERT INTO timing_eval_run ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})"
            params = tuple(run_row[column] for column in columns)
        else:
            updates = ', '.join(f'{column}=VALUES({column})' for column in columns if column != 'run_id')
            sql = (f"INSERT INTO timing_eval_run ({', '.join(columns)}) "
                   f"VALUES ({', '.join(['%s'] * len(columns))}) ON DUPLICATE KEY UPDATE {updates}")
            params = tuple(run_row[column] for column in columns)
        self._execute(sql, params)

    def initialize(self, state):
        self.connection.begin()
        self.metrics['transactions'] += 1
        try:
            self._sync_state(None, state, 0)
            self._sync_work_queue(state)
            self._append_state_stream(None, state, 0)
            self._append_stream_record('initialization', payload={'sim_time': state['time']})
            checkpoint = _json(state)
            self._execute('INSERT INTO timing_eval_checkpoint VALUES (%s, 0, 0, %s)',
                          (self.run_id, checkpoint))
            self._flush_stream_records()
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            self._discard_stream_records()
            raise

    def load_state(self):
        run = self._execute('SELECT * FROM timing_eval_run WHERE run_id=%s',
                            (self.run_id,), fetch=True)
        if not run:
            raise KeyError(f'Unknown timing evaluation run: {self.run_id}')
        run = run[0]
        self.entity_version = run['entity_version']
        state = _loads(run['aux_json'])
        state.update({'version': run['snapshot_version'], 'time': run['sim_time'],
                      'seed': run['seed'], 'event_sequence': run['event_sequence'],
                      'schedule_sequence': run['schedule_sequence'],
                      'random_state': _loads(run['random_state_json'])})
        locations = self._execute('SELECT * FROM timing_eval_location WHERE run_id=%s ORDER BY ordinal',
                                  (self.run_id,), fetch=True)
        state['locations'] = {}
        for row in locations:
            value = _loads(row['payload_json'])
            value.update({'id': row['location_id'], 'kind': row['kind']})
            if row['floor'] is not None:
                value['floor'] = row['floor']
            if row['name'] is not None:
                value['name'] = row['name']
            state['locations'][row['location_id']] = value
        connections = self._execute('SELECT payload_json FROM timing_eval_connection WHERE run_id=%s ORDER BY ordinal',
                                    (self.run_id,), fetch=True)
        state['connections'] = [_loads(row['payload_json']) for row in connections]
        people = self._execute('SELECT * FROM timing_eval_person WHERE run_id=%s ORDER BY ordinal',
                               (self.run_id,), fetch=True)
        state['people'] = {}
        shapes = {}
        for row in people:
            person = _loads(row['payload_json'])
            shapes[row['person_id']] = person.pop('__fact_shapes', {})
            infection = person.pop('__infection_payload', {})
            infection['status'] = row['infection_status']
            person.update({'id': row['person_id'], 'role': row['role'], 'age': row['age'],
                           'gender': row['gender'], 'location': row['location_id'],
                           'health': row['health'], 'infection': infection})
            state['people'][row['person_id']] = person
        activities = self._execute('SELECT person_id, payload_json FROM timing_eval_activity WHERE run_id=%s',
                                   (self.run_id,), fetch=True)
        for row in activities:
            state['people'][row['person_id']]['activity'] = _loads(row['payload_json'])
        relationships = self._execute('SELECT owner_id, payload_json FROM timing_eval_relationship WHERE run_id=%s ORDER BY owner_id, ordinal',
                                      (self.run_id,), fetch=True)
        for person in state['people'].values():
            person['relationships'] = []
        for row in relationships:
            owner = row['owner_id']
            state['people'][owner]['relationships'].append(_loads(row['payload_json']))
        facts = self._execute('SELECT owner_id, fact_kind, item_key, ordinal, container_kind, payload_json FROM timing_eval_person_fact WHERE run_id=%s ORDER BY owner_id, fact_kind, ordinal, item_key',
                              (self.run_id,), fetch=True)
        collected = defaultdict(list)
        for row in facts:
            collected[(row['owner_id'], row['fact_kind'])].append((row, _loads(row['payload_json'])))
        for person_id, person in state['people'].items():
            for fact_kind, container in shapes[person_id].items():
                entries = collected.get((person_id, fact_kind), [])
                if container == 'dict':
                    person[fact_kind] = {row['item_key']: value for row, value in entries}
                else:
                    person[fact_kind] = [value for _, value in entries]
        scheduled = self._execute('SELECT payload_json FROM timing_eval_scheduled_work WHERE run_id=%s ORDER BY sequence_no, work_id',
                                  (self.run_id,), fetch=True)
        state['schedule'] = [_loads(row['payload_json']) for row in scheduled]
        tasks = self._execute('SELECT task_id, payload_json FROM timing_eval_task WHERE run_id=%s ORDER BY ordinal',
                              (self.run_id,), fetch=True)
        state['work_tasks'] = {row['task_id']: _loads(row['payload_json']) for row in tasks}
        return state

    def open_boundary(self):
        rows = self._execute("SELECT * FROM timing_eval_boundary WHERE run_id=%s AND status IN ('frozen','answered') ORDER BY sequence_no LIMIT 1",
                             (self.run_id,), fetch=True)
        if not rows:
            return None
        boundary = rows[0]
        decisions = self._execute('SELECT * FROM timing_eval_decision WHERE run_id=%s AND boundary_sequence=%s ORDER BY ordinal',
                                  (self.run_id, boundary['sequence_no']), fetch=True)
        boundary['decisions'] = decisions
        return boundary

    def next_boundary_sequence(self):
        return self._execute('SELECT COALESCE(MAX(sequence_no), 0) + 1 AS n FROM timing_eval_boundary WHERE run_id=%s',
                             (self.run_id,), fetch=True)[0]['n']

    def run_exists(self):
        return bool(self._execute('SELECT run_id FROM timing_eval_run WHERE run_id=%s',
                                  (self.run_id,), fetch=True))

    def acquire_run_lease(self):
        """Fence prior workers before a restarted evaluator resumes this run."""
        self.connection.begin()
        self.metrics['transactions'] += 1
        try:
            rows = self._execute(
                'SELECT entity_version FROM timing_eval_run WHERE run_id=%s FOR UPDATE',
                (self.run_id,), fetch=True)
            if not rows:
                raise RuntimeError('Cannot acquire a lease for a missing run')
            self._execute(
                'UPDATE timing_eval_run SET lease_owner=%s, lease_token=%s WHERE run_id=%s',
                (self.lease_owner, self.lease_token, self.run_id))
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def _check_run_fence(self, run_row):
        if (run_row['lease_owner'] != self.lease_owner
                or run_row['lease_token'] != self.lease_token):
            raise RuntimeError('Run ownership/fencing token mismatch')

    def freeze_boundary(self, sequence, state_version, sim_time, requests, reasons_by_person=None):
        self.connection.begin()
        self.metrics['transactions'] += 1
        try:
            rows = self._execute('SELECT entity_version, lease_owner, lease_token FROM timing_eval_run WHERE run_id=%s FOR UPDATE',
                                 (self.run_id,), fetch=True)
            if rows:
                self._check_run_fence(rows[0])
            if not rows or rows[0]['entity_version'] != state_version:
                raise RuntimeError('Run state version changed before decision batch freeze')
            self._execute('INSERT INTO timing_eval_boundary (run_id, sequence_no, sim_time, run_version, status, request_count, work_json) VALUES (%s, %s, %s, %s, %s, %s, NULL)',
                          (self.run_id, sequence, sim_time, state_version, 'frozen', len(requests)))
            self._append_stream_record('decision_batch_frozen', payload={
                'boundary_sequence': sequence, 'sim_time': sim_time,
                'run_version': state_version, 'request_count': len(requests),
            })
            for ordinal, request in enumerate(requests):
                person_id = request['person_id']
                reasons = (reasons_by_person or {}).get(person_id, [])
                self._execute('INSERT INTO timing_eval_decision (run_id, boundary_sequence, person_id, ordinal, status, reason_json, request_json, answer_json) VALUES (%s, %s, %s, %s, %s, %s, %s, NULL)',
                              (self.run_id, sequence, person_id, ordinal, 'frozen', _json(reasons), _json(request)))
                self._append_stream_record('decision_request', payload={
                    'boundary_sequence': sequence, 'person_id': person_id,
                    'ordinal': ordinal, 'reasons': reasons, 'request': request,
                })
            self._flush_stream_records()
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            self._discard_stream_records()
            raise

    def save_answers(self, sequence, answers):
        self.connection.begin()
        self.metrics['transactions'] += 1
        try:
            run_rows = self._execute(
                'SELECT entity_version, lease_owner, lease_token FROM timing_eval_run WHERE run_id=%s FOR UPDATE',
                (self.run_id,), fetch=True)
            if not run_rows:
                raise RuntimeError('Decision answer belongs to a missing run')
            self._check_run_fence(run_rows[0])
            boundary_rows = self._execute(
                'SELECT run_version, status FROM timing_eval_boundary WHERE run_id=%s AND sequence_no=%s FOR UPDATE',
                (self.run_id, sequence), fetch=True)
            if not boundary_rows:
                raise RuntimeError('Answer has no frozen decision boundary')
            for person_id, answer in answers.items():
                rows = self._execute('SELECT answer_json FROM timing_eval_decision WHERE run_id=%s AND boundary_sequence=%s AND person_id=%s FOR UPDATE',
                                     (self.run_id, sequence, person_id), fetch=True)
                if not rows:
                    raise RuntimeError('Answer has no frozen decision request')
                existing = _loads(rows[0]['answer_json']) if rows[0]['answer_json'] else None
                if existing is not None and existing != answer:
                    raise RuntimeError('Duplicate decision answer differs from persisted answer')
                if existing is None:
                    if (boundary_rows[0]['run_version'] != run_rows[0]['entity_version']
                            or boundary_rows[0]['status'] not in ('frozen', 'answered')):
                        raise RuntimeError('Stale decision answer cannot be persisted')
                    self._execute("UPDATE timing_eval_decision SET answer_json=%s, status='answered' WHERE run_id=%s AND boundary_sequence=%s AND person_id=%s",
                                  (_json(answer), self.run_id, sequence, person_id))
                    self._append_stream_record('decision_answer', payload={
                        'boundary_sequence': sequence, 'person_id': person_id,
                        'answer': answer,
                    })
            remaining = self._execute("SELECT COUNT(*) AS count FROM timing_eval_decision WHERE run_id=%s AND boundary_sequence=%s AND status!='answered'",
                                      (self.run_id, sequence), fetch=True)[0]['count']
            if not remaining:
                self._execute("UPDATE timing_eval_boundary SET status='answered' WHERE run_id=%s AND sequence_no=%s AND status='frozen'",
                              (self.run_id, sequence))
            self._flush_stream_records()
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            self._discard_stream_records()
            raise

    def commit_boundary(self, sequence, expected_version, before_state, after_state, events,
                        checkpoint_interval=5):
        next_version = expected_version + 1
        if not self._dispatch_transaction_open:
            self.connection.begin()
            self.metrics['transactions'] += 1
        try:
            run = self._execute('SELECT entity_version, lease_owner, lease_token FROM timing_eval_run WHERE run_id=%s FOR UPDATE',
                                (self.run_id,), fetch=True)
            if run:
                self._check_run_fence(run[0])
            if not run or run[0]['entity_version'] != expected_version:
                raise RuntimeError('Stale decision batch cannot commit against a newer run state')
            boundary = self._execute('SELECT status, run_version FROM timing_eval_boundary WHERE run_id=%s AND sequence_no=%s FOR UPDATE',
                                     (self.run_id, sequence), fetch=True)
            if not boundary or boundary[0]['status'] != 'answered' or boundary[0]['run_version'] != expected_version:
                raise RuntimeError('Boundary is not an answered batch for the expected state version')
            self._sync_state(before_state, after_state, next_version)
            self._sync_work_queue(after_state, sequence)
            self._append_state_stream(before_state, after_state, next_version)
            self._append_stream_record('boundary_commit', payload={
                'boundary_sequence': sequence, 'run_version': next_version,
                'sim_time': after_state['time'],
                'random_state': after_state.get('random_state'),
                'work_json': self._execute(
                    'SELECT work_json FROM timing_eval_boundary WHERE run_id=%s AND sequence_no=%s',
                    (self.run_id, sequence), fetch=True)[0]['work_json'],
            })
            self._execute("UPDATE timing_eval_work_queue SET status='handled' WHERE run_id=%s AND status='claimed' AND boundary_sequence=%s",
                          (self.run_id, sequence))
            next_sequence = self._execute('SELECT COALESCE(MAX(sequence_no), 0) AS n FROM timing_eval_event WHERE run_id=%s',
                                          (self.run_id,), fetch=True)[0]['n']
            for event in events:
                next_sequence += 1
                event_id = event['id']
                source_id = ((event.get('data') or {}).get('source_event_id')
                             or (event.get('data') or {}).get('request_event_id'))
                self._execute('INSERT INTO timing_eval_event VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)',
                              (self.run_id, next_sequence, event_id, event.get('moment', after_state['time']),
                               event['kind'], event.get('location'), _json(event.get('actors', [])),
                               source_id, _json(event)))
                self._append_stream_record('domain_event', payload=event)
            self._execute("UPDATE timing_eval_boundary SET status='committed' WHERE run_id=%s AND sequence_no=%s",
                          (self.run_id, sequence))
            if sequence % checkpoint_interval == 0:
                self._execute('INSERT INTO timing_eval_checkpoint VALUES (%s, %s, %s, %s)',
                              (self.run_id, sequence, next_version, _json(after_state)))
            self._flush_stream_records()
            self.connection.commit()
            self._dispatch_transaction_open = False
            self.entity_version = next_version
        except Exception:
            self.connection.rollback()
            self._discard_stream_records()
            self._dispatch_transaction_open = False
            raise

    def rollback_dispatch(self):
        if self._dispatch_transaction_open:
            self.connection.rollback()
            self._dispatch_transaction_open = False

    def load_decisions(self):
        rows = self._execute('SELECT boundary_sequence, person_id, ordinal, request_json, answer_json FROM timing_eval_decision WHERE run_id=%s AND status=\'answered\' ORDER BY boundary_sequence, ordinal',
                             (self.run_id,), fetch=True)
        return [{**row, 'request_json': _loads(row['request_json']),
                 'answer_json': _loads(row['answer_json'])} for row in rows]

    def load_events(self):
        rows = self._execute('SELECT payload_json FROM timing_eval_event WHERE run_id=%s ORDER BY sequence_no',
                             (self.run_id,), fetch=True)
        return [_loads(row['payload_json']) for row in rows]

    def _append_stream_record(self, record_kind, *, table=None, key=None,
                              operation=None, entity=None, payload=None):
        if not self.event_stream_enabled:
            return
        if self._stream_sequence is None:
            self._stream_sequence = self._execute(
                'SELECT COALESCE(MAX(stream_sequence), 0) AS n FROM timing_eval_stream WHERE run_id=%s',
                (self.run_id,), fetch=True)[0]['n']
        self._stream_sequence += 1
        sequence = self._stream_sequence
        self._pending_stream_records.append((
            self.run_id, sequence, record_kind, table,
            _json(key) if key is not None else None, operation,
            _json(entity) if entity is not None else None,
            _json(payload) if payload is not None else None))

    def _flush_stream_records(self):
        if not self._pending_stream_records:
            return
        rows = self._pending_stream_records
        with self.connection.cursor() as cursor:
            cursor.executemany(
                'INSERT INTO timing_eval_stream VALUES (%s, %s, %s, %s, %s, %s, %s, %s)', rows)
            self.metrics['queries'] += 1
            self.metrics['bytes_written'] += sum(len(_json(row).encode()) for row in rows)
            self.metrics['rows_written'] += max(cursor.rowcount, 0)
        self._pending_stream_records = []

    def _discard_stream_records(self):
        self._pending_stream_records = []
        self._stream_sequence = None

    def _append_state_stream(self, before_state, after_state, entity_version):
        if not self.event_stream_enabled:
            return
        before = self._entity_records(before_state, entity_version - 1) if before_state else {}
        after = self._entity_records(after_state, entity_version)
        for table, (primary_key, _columns) in [('timing_eval_run', (('run_id',), tuple(after['timing_eval_run'][0]))), *_STATE_TABLES.items()]:
            old_rows = {tuple(row[key] for key in primary_key): row
                        for row in before.get(table, [])}
            new_rows = {tuple(row[key] for key in primary_key): row
                        for row in after[table]}
            for key in sorted(set(old_rows) | set(new_rows), key=str):
                old, new = old_rows.get(key), new_rows.get(key)
                if old == new:
                    continue
                self._append_stream_record(
                    'state_entity', table=table, key=list(key),
                    operation='upsert' if new is not None else 'delete', entity=new)

    def append_decision_stream_record(self, record_kind, payload):
        """Record frozen decision packets and answers in the authoritative stream."""
        self._append_stream_record(record_kind, payload=payload)

    def rebuild_entity_projections_from_stream(self):
        """Rebuild typed current-state rows from the append-only entity stream."""
        if not self.event_stream_enabled:
            raise RuntimeError('Entity projection rebuild requires the event stream variant')
        records = self._execute(
            'SELECT record_kind, entity_table, entity_key, operation, entity_json, payload_json '
            'FROM timing_eval_stream WHERE run_id=%s ORDER BY stream_sequence',
            (self.run_id,), fetch=True)
        latest = {}
        for record in records:
            if record['record_kind'] != 'state_entity':
                continue
            table = record['entity_table']
            key = tuple(_loads(record['entity_key']))
            if record['operation'] == 'delete':
                latest.pop((table, key), None)
            else:
                latest[(table, key)] = _loads(record['entity_json'])
        self.connection.begin()
        self.metrics['transactions'] += 1
        try:
            lease_rows = self._execute(
                'SELECT lease_owner, lease_token FROM timing_eval_run WHERE run_id=%s FOR UPDATE',
                (self.run_id,), fetch=True)
            if lease_rows:
                run_row = latest.get(('timing_eval_run', (self.run_id,)))
                if run_row:
                    run_row['lease_owner'] = lease_rows[0]['lease_owner']
                    run_row['lease_token'] = lease_rows[0]['lease_token']
            for table in ('timing_eval_run', *_STATE_TABLES):
                self._execute(f'DELETE FROM {table} WHERE run_id=%s', (self.run_id,))
            self._execute('DELETE FROM timing_eval_boundary WHERE run_id=%s', (self.run_id,))
            self._execute('DELETE FROM timing_eval_decision WHERE run_id=%s', (self.run_id,))
            self._execute('DELETE FROM timing_eval_event WHERE run_id=%s', (self.run_id,))
            self._execute('DELETE FROM timing_eval_work_queue WHERE run_id=%s', (self.run_id,))
            for (table, _key), row in latest.items():
                columns = tuple(row)
                values = tuple(row[column] for column in columns)
                self._execute(
                    f"INSERT INTO {table} ({', '.join(columns)}) "
                    f"VALUES ({', '.join(['%s'] * len(columns))})",
                    values)
            self._rebuild_stream_history(records)
            self._execute(
                "UPDATE timing_eval_boundary b SET status='answered' "
                "WHERE b.run_id=%s AND b.status='frozen' AND b.request_count=("
                "SELECT COUNT(*) FROM timing_eval_decision d WHERE d.run_id=b.run_id "
                "AND d.boundary_sequence=b.sequence_no AND d.status='answered')",
                (self.run_id,))
            self._sync_work_queue(self.load_state())
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def _rebuild_stream_history(self, records):
        event_sequence = 0
        for record in records:
            kind = record['record_kind']
            if kind not in ('decision_batch_frozen', 'decision_request',
                            'decision_answer', 'boundary_commit', 'domain_event'):
                continue
            payload = _loads(record['payload_json'])
            if kind == 'decision_batch_frozen':
                self._execute(
                    'INSERT INTO timing_eval_boundary (run_id, sequence_no, sim_time, run_version, status, request_count, work_json) VALUES (%s, %s, %s, %s, %s, %s, NULL)',
                    (self.run_id, payload['boundary_sequence'], payload['sim_time'],
                     payload['run_version'], 'frozen', payload['request_count']))
            elif kind == 'decision_request':
                self._execute(
                    'INSERT INTO timing_eval_decision (run_id, boundary_sequence, person_id, ordinal, status, reason_json, request_json, answer_json) VALUES (%s, %s, %s, %s, %s, %s, %s, NULL)',
                    (self.run_id, payload['boundary_sequence'], payload['person_id'],
                     payload['ordinal'], 'frozen', _json(payload['reasons']),
                     _json(payload['request'])))
            elif kind == 'decision_answer':
                self._execute(
                    "UPDATE timing_eval_decision SET answer_json=%s, status='answered' WHERE run_id=%s AND boundary_sequence=%s AND person_id=%s",
                    (_json(payload['answer']), self.run_id,
                     payload['boundary_sequence'], payload['person_id']))
            elif kind == 'boundary_commit':
                work_json = payload.get('work_json')
                if work_json is not None and not isinstance(work_json, str):
                    work_json = _json(work_json)
                self._execute(
                    "UPDATE timing_eval_boundary SET status='committed', work_json=%s WHERE run_id=%s AND sequence_no=%s",
                    (work_json, self.run_id, payload['boundary_sequence']))
            elif kind == 'domain_event':
                event_sequence += 1
                event = payload
                source_id = ((event.get('data') or {}).get('source_event_id')
                             or (event.get('data') or {}).get('request_event_id'))
                self._execute(
                    'INSERT INTO timing_eval_event VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)',
                    (self.run_id, event_sequence, event['id'], event.get('moment', 0),
                     event['kind'], event.get('location'), _json(event.get('actors', [])),
                     source_id, _json(event)))

    def explain_paths(self, sim_time):
        return {
            'due_work': self._execute(
                "EXPLAIN SELECT work_id FROM timing_eval_work_queue WHERE run_id=%s AND status='pending' AND due_at<=%s ORDER BY due_at, phase_rank, sequence_no",
                (self.run_id, sim_time), fetch=True),
            'person_context': self._execute(
                'EXPLAIN SELECT person_id, role, age, location_id FROM timing_eval_person WHERE run_id=%s ORDER BY person_id',
                (self.run_id,), fetch=True),
        }

    def load_checkpoint(self, sequence=0):
        rows = self._execute('SELECT state_json FROM timing_eval_checkpoint WHERE run_id=%s AND boundary_sequence=%s',
                             (self.run_id, sequence), fetch=True)
        return _loads(rows[0]['state_json']) if rows else None
