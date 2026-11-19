"""model shift: subjek, shift, penugasan meja

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-19 13:22:50.919259

Rev. 2026-11-19 (arsitektur §8): unit kerja berubah dari "1 sesi = 1 peserta × 1
meja" menjadi shift (2 sesi × N menit, subjek bertukar meja di sesi 2).

- `participants` → `subjects` (`SUB-XXXXXX`);
- `sessions` → `shifts` + `shift_assignments` (kolom jadwal PVT lama ikut hilang);
- `session_events` dan `recording_segments` dibuat ulang dengan `shift_id`
  (dan `station_id` wajib untuk segmen).

Data model lama tidak bisa dipetakan otomatis ke model baru (kode P01 tidak sama
dengan subject_id, satu sesi tidak sama dengan satu shift). Karena itu migrasi
**menolak berjalan** bila tabel lama masih berisi data, alih-alih menghapusnya
diam-diam. Hal yang sama berlaku untuk downgrade. Tabel `admin_account` dan
`stations` tidak berubah.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Nilai ditulis apa adanya (bukan diimpor dari app.models) agar migrasi tidak ikut
# berubah bila kode aplikasi berubah.
_CROCKFORD = '[0-9A-HJKMNP-TV-Z]'


def _guard_empty(tables: list[str], direction: str) -> None:
    conn = op.get_bind()
    filled = {
        table: count
        for table in tables
        if (count := conn.execute(sa.text(f'SELECT COUNT(*) FROM {table}')).scalar())
    }
    if filled:
        detail = ', '.join(f'{t} ({n} baris)' for t, n in filled.items())
        raise RuntimeError(
            f'Migrasi 0002 {direction} dibatalkan: tabel berikut masih berisi data: {detail}. '
            'Data model lama/baru tidak bisa dipetakan otomatis. Cadangkan dan kosongkan '
            'tabel tersebut secara sadar sebelum menjalankan migrasi ini.'
        )


def _drop_v1_tables() -> None:
    with op.batch_alter_table('session_events', schema=None) as batch_op:
        batch_op.drop_index('ix_session_events_session')
        batch_op.drop_index('ix_session_events_server_ts')
    op.drop_table('session_events')

    with op.batch_alter_table('recording_segments', schema=None) as batch_op:
        batch_op.drop_index('ix_recording_segments_session')
    op.drop_table('recording_segments')

    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.drop_index('uq_sessions_station_recording')
        batch_op.drop_index('uq_sessions_participant_active')
        batch_op.drop_index('ix_sessions_status')
    op.drop_table('sessions')
    op.drop_table('participants')


def upgrade() -> None:
    """Upgrade schema."""
    _guard_empty(['participants', 'sessions', 'session_events', 'recording_segments'], 'upgrade')
    _drop_v1_tables()

    op.create_table('subjects',
    sa.Column('subject_id', sa.String(length=10), nullable=False),
    sa.Column('note', sa.String(length=80), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint(f"subject_id GLOB 'SUB-{_CROCKFORD * 6}'", name='ck_subjects_id_format'),
    sa.PrimaryKeyConstraint('subject_id')
    )

    op.create_table('shifts',
    sa.Column('shift_id', sa.String(length=11), nullable=False),
    sa.Column('label', sa.String(length=48), nullable=False),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('recording_lock', sa.Integer(), nullable=True),
    sa.Column('session_duration_min', sa.Integer(), nullable=False),
    sa.Column('sessions_per_shift', sa.Integer(), nullable=False),
    sa.Column('test_mode', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('start_requested_at', sa.DateTime(), nullable=True),
    sa.Column('first_segment_at', sa.DateTime(), nullable=True),
    sa.Column('swap_at', sa.DateTime(), nullable=True),
    sa.Column('auto_stop_at', sa.DateTime(), nullable=True),
    sa.Column('stop_requested_at', sa.DateTime(), nullable=True),
    sa.Column('finalized_at', sa.DateTime(), nullable=True),
    sa.Column('stop_reason', sa.String(length=16), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('recording_dir', sa.String(length=255), nullable=True),
    sa.CheckConstraint("(status IN ('recording', 'stopping') AND recording_lock IS NOT NULL AND recording_lock = 1) OR (status NOT IN ('recording', 'stopping') AND recording_lock IS NULL)", name='ck_shifts_recording_lock'),
    sa.CheckConstraint(f"shift_id GLOB 'SH-{_CROCKFORD * 8}'", name='ck_shifts_id_format'),
    sa.CheckConstraint("status IN ('prepared', 'recording', 'stopping', 'finalized', 'cancelled', 'error')", name='ck_shifts_status'),
    sa.CheckConstraint("stop_reason IS NULL OR stop_reason IN ('manual', 'auto_duration', 'error')", name='ck_shifts_stop_reason'),
    sa.CheckConstraint('session_duration_min > 0', name='ck_shifts_duration_positive'),
    sa.CheckConstraint('sessions_per_shift = 2', name='ck_shifts_two_sessions'),
    sa.PrimaryKeyConstraint('shift_id'),
    sa.UniqueConstraint('recording_lock', name='uq_shifts_recording_lock')
    )
    with op.batch_alter_table('shifts', schema=None) as batch_op:
        batch_op.create_index('ix_shifts_status', ['status'], unique=False)

    op.create_table('shift_assignments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('shift_id', sa.String(length=11), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('station_id', sa.Integer(), nullable=False),
    sa.Column('subject_id', sa.String(length=10), nullable=False),
    sa.Column('starts_at', sa.DateTime(), nullable=True),
    sa.Column('ends_at', sa.DateTime(), nullable=True),
    sa.CheckConstraint('seq BETWEEN 1 AND 2', name='ck_shift_assignments_seq'),
    sa.ForeignKeyConstraint(['shift_id'], ['shifts.shift_id'], ),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.ForeignKeyConstraint(['subject_id'], ['subjects.subject_id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('shift_id', 'seq', 'station_id', name='uq_shift_assignments_station'),
    sa.UniqueConstraint('shift_id', 'seq', 'subject_id', name='uq_shift_assignments_subject')
    )
    with op.batch_alter_table('shift_assignments', schema=None) as batch_op:
        batch_op.create_index('ix_shift_assignments_subject', ['subject_id'], unique=False)

    op.create_table('recording_segments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('shift_id', sa.String(length=11), nullable=False),
    sa.Column('station_id', sa.Integer(), nullable=False),
    sa.Column('file_path', sa.String(length=512), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('file_start_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.Column('duration_s', sa.Double(), nullable=True),
    sa.Column('size_bytes', sa.Integer(), nullable=True),
    sa.CheckConstraint("status IN ('writing', 'complete')", name='ck_recording_segments_status'),
    sa.ForeignKeyConstraint(['shift_id'], ['shifts.shift_id'], ),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('file_path')
    )
    with op.batch_alter_table('recording_segments', schema=None) as batch_op:
        batch_op.create_index('ix_recording_segments_shift', ['shift_id', 'station_id', 'id'], unique=False)

    op.create_table('session_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('shift_id', sa.String(length=11), nullable=True),
    sa.Column('station_id', sa.Integer(), nullable=True),
    sa.Column('type', sa.String(length=64), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('server_ts', sa.DateTime(), nullable=False),
    sa.Column('client_ts', sa.DateTime(), nullable=True),
    sa.Column('payload', sa.JSON(), nullable=True),
    sa.CheckConstraint("source IN ('admin', 'mediamtx', 'system', 'tablet', 'external')", name='ck_session_events_source'),
    sa.ForeignKeyConstraint(['shift_id'], ['shifts.shift_id'], ),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('session_events', schema=None) as batch_op:
        batch_op.create_index('ix_session_events_server_ts', ['server_ts'], unique=False)
        batch_op.create_index('ix_session_events_shift', ['shift_id', 'id'], unique=False)


def downgrade() -> None:
    """Downgrade schema (kembali ke skema 0001)."""
    _guard_empty(['subjects', 'shifts', 'shift_assignments', 'session_events', 'recording_segments'], 'downgrade')

    with op.batch_alter_table('session_events', schema=None) as batch_op:
        batch_op.drop_index('ix_session_events_shift')
        batch_op.drop_index('ix_session_events_server_ts')
    op.drop_table('session_events')

    with op.batch_alter_table('recording_segments', schema=None) as batch_op:
        batch_op.drop_index('ix_recording_segments_shift')
    op.drop_table('recording_segments')

    with op.batch_alter_table('shift_assignments', schema=None) as batch_op:
        batch_op.drop_index('ix_shift_assignments_subject')
    op.drop_table('shift_assignments')

    with op.batch_alter_table('shifts', schema=None) as batch_op:
        batch_op.drop_index('ix_shifts_status')
    op.drop_table('shifts')
    op.drop_table('subjects')

    # Skema 0001 (lihat 0001_initial_schema.py), dibuat ulang kosong.
    op.create_table('participants',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=4), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint("code GLOB 'P[0-9][0-9]' OR code GLOB 'P[0-9][0-9][0-9]'", name='ck_participants_code_format'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code')
    )
    op.create_table('sessions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('participant_id', sa.Integer(), nullable=False),
    sa.Column('station_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('target_duration_min', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('start_requested_at', sa.DateTime(), nullable=True),
    sa.Column('first_segment_at', sa.DateTime(), nullable=True),
    sa.Column('auto_stop_at', sa.DateTime(), nullable=True),
    sa.Column('stop_requested_at', sa.DateTime(), nullable=True),
    sa.Column('finalized_at', sa.DateTime(), nullable=True),
    sa.Column('stop_reason', sa.String(length=16), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('recording_dir', sa.String(length=255), nullable=True),
    sa.Column('planned_start', sa.DateTime(), nullable=True),
    sa.Column('planned_end', sa.DateTime(), nullable=True),
    sa.Column('pvt_duration_min', sa.Integer(), nullable=True),
    sa.Column('pvt_buffer_min', sa.Integer(), nullable=True),
    sa.CheckConstraint("status IN ('prepared', 'recording', 'stopping', 'finalized', 'cancelled', 'error')", name='ck_sessions_status'),
    sa.CheckConstraint("stop_reason IS NULL OR stop_reason IN ('manual', 'auto_duration', 'error')", name='ck_sessions_stop_reason'),
    sa.CheckConstraint('target_duration_min > 0', name='ck_sessions_target_positive'),
    sa.ForeignKeyConstraint(['participant_id'], ['participants.id'], ),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.create_index('ix_sessions_status', ['status'], unique=False)
        batch_op.create_index('uq_sessions_participant_active', ['participant_id'], unique=True, sqlite_where=sa.text("status IN ('prepared', 'recording', 'stopping')"))
        batch_op.create_index('uq_sessions_station_recording', ['station_id'], unique=True, sqlite_where=sa.text("status IN ('recording', 'stopping')"))

    op.create_table('recording_segments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.String(length=36), nullable=False),
    sa.Column('file_path', sa.String(length=512), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('file_start_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.Column('duration_s', sa.Double(), nullable=True),
    sa.Column('size_bytes', sa.Integer(), nullable=True),
    sa.CheckConstraint("status IN ('writing', 'complete')", name='ck_recording_segments_status'),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('file_path')
    )
    with op.batch_alter_table('recording_segments', schema=None) as batch_op:
        batch_op.create_index('ix_recording_segments_session', ['session_id', 'id'], unique=False)

    op.create_table('session_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.String(length=36), nullable=True),
    sa.Column('station_id', sa.Integer(), nullable=True),
    sa.Column('type', sa.String(length=64), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('server_ts', sa.DateTime(), nullable=False),
    sa.Column('client_ts', sa.DateTime(), nullable=True),
    sa.Column('payload', sa.JSON(), nullable=True),
    sa.CheckConstraint("source IN ('admin', 'mediamtx', 'system', 'tablet', 'external')", name='ck_session_events_source'),
    sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], ),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('session_events', schema=None) as batch_op:
        batch_op.create_index('ix_session_events_server_ts', ['server_ts'], unique=False)
        batch_op.create_index('ix_session_events_session', ['session_id', 'id'], unique=False)
