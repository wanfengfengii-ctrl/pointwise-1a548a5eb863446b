from sqlite3 import Connection

from source.revisions import SourceRevision
from source.timing import TimeWindow
from source.transcripts import TranscriptSegment


def ensure_source_schema(connection: Connection) -> None:
    # Decimal text stores integer milliseconds exactly without SQLite's int64 limit.
    connection.execute('''
        CREATE TABLE IF NOT EXISTS source_revisions (
            revision_id INTEGER PRIMARY KEY,
            recording_id TEXT NOT NULL,
            duration_ms TEXT NOT NULL
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS transcript_segments (
            revision_id INTEGER NOT NULL REFERENCES source_revisions(revision_id),
            ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
            start_ms TEXT NOT NULL,
            end_ms TEXT NOT NULL,
            text TEXT NOT NULL,
            PRIMARY KEY (revision_id, ordinal)
        )
    ''')


def insert_source_revision(connection: Connection, revision: SourceRevision) -> int:
    cursor = connection.execute(
        'INSERT INTO source_revisions (recording_id, duration_ms) VALUES (?, ?)',
        (revision.recording_id, str(revision.duration_ms)),
    )
    revision_id = cursor.lastrowid
    connection.executemany(
        '''INSERT INTO transcript_segments (revision_id, ordinal, start_ms, end_ms, text)
           VALUES (?, ?, ?, ?, ?)''',
        ((revision_id, ordinal, str(segment.window.start_ms), str(segment.window.end_ms), segment.text)
         for ordinal, segment in enumerate(revision.segments)),
    )
    return revision_id


def find_source_revision(connection: Connection, revision_id: int) -> SourceRevision | None:
    header = connection.execute(
        'SELECT recording_id, duration_ms FROM source_revisions WHERE revision_id = ?',
        (revision_id,),
    ).fetchone()
    if header is None:
        return None

    rows = connection.execute(
        '''SELECT start_ms, end_ms, text FROM transcript_segments
           WHERE revision_id = ? ORDER BY ordinal''',
        (revision_id,),
    )
    segments = tuple(
        TranscriptSegment(TimeWindow(int(row['start_ms']), int(row['end_ms'])), row['text'])
        for row in rows
    )
    return SourceRevision(header['recording_id'], int(header['duration_ms']), segments)
