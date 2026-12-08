"""pelabelan mata: konfigurasi berversi, kalibrasi EAR, dan label per window PERCLOS
Revision ID: 0007
Revises: 0006
Create Date: 2026-12-07 15:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0007'
down_revision: Union[str, Sequence[str], None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Hanya menambah tabel; tabel lama tidak diubah."""
    op.create_table(
        'labeling_configs',
        sa.Column('config_version', sa.String(length=16), nullable=False),
        sa.Column('config', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('config_version'),
    )
    op.create_table(
        'labeling_shift_configs',
        sa.Column('shift_id', sa.String(length=11), nullable=False),
        sa.Column('config_version', sa.String(length=16), nullable=False),
        sa.Column('pinned_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['shift_id'], ['shifts.shift_id']),
        sa.ForeignKeyConstraint(['config_version'], ['labeling_configs.config_version']),
        sa.PrimaryKeyConstraint('shift_id'),
    )
    op.create_table(
        'eye_calibrations',
        sa.Column('calibration_id', sa.String(length=12), nullable=False),
        sa.Column('subject_id', sa.String(length=10), nullable=False),
        sa.Column('station_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=8), nullable=False),
        sa.Column('method', sa.String(length=32), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('requested_phase', sa.String(length=8), nullable=True),
        sa.Column('requested_at', sa.DateTime(), nullable=True),
        sa.Column('capture_starts_at', sa.DateTime(), nullable=True),
        sa.Column('capture_ends_at', sa.DateTime(), nullable=True),
        sa.Column('ear_open_left', sa.Double(), nullable=True),
        sa.Column('ear_open_right', sa.Double(), nullable=True),
        sa.Column('ear_closed_left', sa.Double(), nullable=True),
        sa.Column('ear_closed_right', sa.Double(), nullable=True),
        sa.Column('yaw_ref', sa.Double(), nullable=True),
        sa.Column('pitch_ref', sa.Double(), nullable=True),
        sa.Column('open_samples', sa.Integer(), nullable=True),
        sa.Column('closed_samples', sa.Integer(), nullable=True),
        sa.Column('closure_ratio', sa.Double(), nullable=True),
        sa.Column('threshold_left', sa.Double(), nullable=True),
        sa.Column('threshold_right', sa.Double(), nullable=True),
        sa.Column('config_version', sa.String(length=16), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint("status IN ('PENDING', 'VALID', 'INVALID')", name='ck_eye_calibrations_status'),
        sa.CheckConstraint("requested_phase IS NULL OR requested_phase IN ('open', 'closed')",
                           name='ck_eye_calibrations_phase'),
        sa.ForeignKeyConstraint(['subject_id'], ['subjects.subject_id']),
        sa.ForeignKeyConstraint(['station_id'], ['stations.id']),
        sa.PrimaryKeyConstraint('calibration_id'),
    )
    op.create_index('ix_eye_calibrations_subject', 'eye_calibrations', ['subject_id', 'station_id', 'created_at'])
    op.create_table(
        'perclos_windows',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('window_id', sa.String(length=64), nullable=False),
        sa.Column('shift_id', sa.String(length=11), nullable=False),
        sa.Column('assignment_id', sa.Integer(), nullable=False),
        sa.Column('station_id', sa.Integer(), nullable=False),
        sa.Column('session_id', sa.String(length=24), nullable=False),
        sa.Column('participant_id', sa.String(length=10), nullable=False),
        sa.Column('source', sa.String(length=8), nullable=False),
        sa.Column('window_index', sa.Integer(), nullable=False),
        sa.Column('window_start', sa.DateTime(), nullable=False),
        sa.Column('window_end', sa.DateTime(), nullable=False),
        sa.Column('window_size_s', sa.Double(), nullable=False),
        sa.Column('stride_s', sa.Double(), nullable=False),
        sa.Column('frames_processed', sa.Integer(), nullable=False),
        sa.Column('frames_valid', sa.Integer(), nullable=False),
        sa.Column('effective_fps', sa.Double(), nullable=False),
        sa.Column('closed_duration_s', sa.Double(), nullable=False),
        sa.Column('open_duration_s', sa.Double(), nullable=False),
        sa.Column('unknown_duration_s', sa.Double(), nullable=False),
        sa.Column('unknown_detail', sa.JSON(), nullable=False),
        sa.Column('valid_coverage', sa.Double(), nullable=False),
        sa.Column('perclos', sa.Double(), nullable=True),
        sa.Column('perclos_threshold', sa.Double(), nullable=False),
        sa.Column('window_quality_status', sa.String(length=24), nullable=False),
        sa.Column('eye_label', sa.Integer(), nullable=True),
        sa.Column('eye_label_status', sa.String(length=24), nullable=False),
        sa.Column('sp7_score', sa.Integer(), nullable=True),
        sa.Column('sp7_timestamp', sa.DateTime(), nullable=True),
        sa.Column('sp7_assessment_id', sa.String(length=13), nullable=True),
        sa.Column('sp7_alignment_delta_s', sa.Double(), nullable=True),
        sa.Column('sp7_matches', sa.JSON(), nullable=True),
        sa.Column('refined_label', sa.Integer(), nullable=True),
        sa.Column('refined_label_status', sa.String(length=24), nullable=False),
        sa.Column('fatigue_sp7_min', sa.Integer(), nullable=False),
        sa.Column('nonfatigue_sp7_max', sa.Integer(), nullable=False),
        sa.Column('calibration_id', sa.String(length=12), nullable=True),
        sa.Column('config_version', sa.String(length=16), nullable=False),
        sa.Column('label_version', sa.String(length=24), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint("source IN ('live', 'offline')", name='ck_perclos_windows_source'),
        sa.CheckConstraint('window_index >= 0', name='ck_perclos_windows_index'),
        sa.CheckConstraint('eye_label IS NULL OR eye_label IN (0, 1)', name='ck_perclos_windows_eye'),
        sa.CheckConstraint('refined_label IS NULL OR refined_label IN (-1, 0, 1)', name='ck_perclos_windows_refined'),
        sa.ForeignKeyConstraint(['shift_id'], ['shifts.shift_id']),
        sa.ForeignKeyConstraint(['assignment_id'], ['shift_assignments.id']),
        sa.ForeignKeyConstraint(['station_id'], ['stations.id']),
        sa.ForeignKeyConstraint(['participant_id'], ['subjects.subject_id']),
        sa.ForeignKeyConstraint(['sp7_assessment_id'], ['assessments.assessment_id']),
        sa.ForeignKeyConstraint(['calibration_id'], ['eye_calibrations.calibration_id']),
        sa.ForeignKeyConstraint(['config_version'], ['labeling_configs.config_version']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('assignment_id', 'source', 'config_version', 'window_index', name='uq_perclos_windows_slot'),
    )
    op.create_index('ix_perclos_windows_shift', 'perclos_windows', ['shift_id', 'assignment_id', 'window_index'])


def downgrade() -> None:
    """Ditolak bila sudah ada label atau kalibrasi: data riset tidak dibuang diam-diam."""
    bind = op.get_bind()
    for table in ('perclos_windows', 'eye_calibrations'):
        count = bind.execute(sa.text(f'SELECT COUNT(*) FROM {table}')).scalar()
        if count:
            raise RuntimeError(f"Downgrade 0007 ditolak: tabel {table} berisi {count} baris. Ekspor dulu.")
    op.drop_index('ix_perclos_windows_shift', table_name='perclos_windows')
    op.drop_table('perclos_windows')
    op.drop_index('ix_eye_calibrations_subject', table_name='eye_calibrations')
    op.drop_table('eye_calibrations')
    op.drop_table('labeling_shift_configs')
    op.drop_table('labeling_configs')
