"""sesi fleksibel: ganti sesi manual, jumlah sesi tidak dibatasi, batas shift

Model shift lama: tepat 2 sesi, pergantian otomatis di menit N. Model baru (24/11): sesi berganti
hanya saat peneliti menekan "Ganti sesi" (operator bertukar meja), jumlah sesi tidak dibatasi,
dan shift berhenti otomatis setelah `max_duration_min` (bawaan ATC_SHIFT_MAX_HOURS = 8 jam).

- `shifts`: CHECK `sessions_per_shift = 2` diganti `>= 1`; kolom baru `max_duration_min`
  (NULL pada shift lama).
- `shift_assignments`: CHECK `seq BETWEEN 1 AND 2` diganti `seq >= 1`.
- Shift `prepared`: penugasan sesi 2 yang dibuat otomatis (belum pernah dimulai) dihapus; sesi
  berikutnya kini dibuat saat Ganti sesi. Riwayat shift lain tidak diubah.
- Menolak berjalan bila ada shift yang sedang merekam/menghentikan (update.sh juga menolak).

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-24 13:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0005'
down_revision: Union[str, Sequence[str], None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _guard_not_recording(direction: str) -> None:
    busy = op.get_bind().execute(
        sa.text("SELECT shift_id FROM shifts WHERE status IN ('recording', 'stopping')")
    ).scalars().all()
    if busy:
        raise RuntimeError(
            f"Migrasi 0005 ({direction}) ditolak: shift {', '.join(busy)} sedang merekam/menghentikan. "
            "Hentikan shift dari dashboard dulu."
        )


def upgrade() -> None:
    """Upgrade schema."""
    _guard_not_recording('upgrade')

    with op.batch_alter_table('shifts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('max_duration_min', sa.Integer(), nullable=True))
        batch_op.drop_constraint('ck_shifts_two_sessions', type_='check')
        batch_op.create_check_constraint('ck_shifts_sessions_positive', 'sessions_per_shift >= 1')
        batch_op.create_check_constraint(
            'ck_shifts_max_duration_positive', 'max_duration_min IS NULL OR max_duration_min > 0'
        )

    with op.batch_alter_table('shift_assignments', schema=None) as batch_op:
        batch_op.drop_constraint('ck_shift_assignments_seq', type_='check')
        batch_op.create_check_constraint('ck_shift_assignments_seq', 'seq >= 1')

    # Shift yang belum dimulai: hapus sesi 2 rencana lama (belum pernah berjalan, tanpa data kuesioner).
    op.execute(
        """
        DELETE FROM shift_assignments
        WHERE seq >= 2 AND starts_at IS NULL
          AND shift_id IN (SELECT shift_id FROM shifts WHERE status = 'prepared')
          AND id NOT IN (SELECT assignment_id FROM questionnaire_participants)
          AND id NOT IN (SELECT assignment_id FROM assessments)
        """
    )
    op.execute(
        """
        UPDATE shifts SET sessions_per_shift = (
            SELECT MAX(seq) FROM shift_assignments a WHERE a.shift_id = shifts.shift_id
        )
        WHERE status = 'prepared'
          AND EXISTS (SELECT 1 FROM shift_assignments a WHERE a.shift_id = shifts.shift_id)
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    _guard_not_recording('downgrade')
    bind = op.get_bind()
    too_many = bind.execute(
        sa.text("SELECT DISTINCT shift_id FROM shift_assignments WHERE seq > 2")
    ).scalars().all()
    if too_many:
        raise RuntimeError(
            f"Downgrade 0005 ditolak: shift {', '.join(too_many)} punya lebih dari 2 sesi "
            "dan tidak bisa diwakili model lama."
        )

    # Shift prepared: buat lagi sesi 2 = kebalikan sesi 1 (seperti model lama).
    op.execute(
        """
        INSERT INTO shift_assignments (shift_id, seq, station_id, subject_id)
        SELECT a.shift_id, 2, a.station_id, b.subject_id
        FROM shift_assignments a
        JOIN shift_assignments b ON b.shift_id = a.shift_id AND b.seq = 1 AND b.station_id != a.station_id
        JOIN shifts s ON s.shift_id = a.shift_id
        WHERE a.seq = 1 AND s.status = 'prepared'
          AND NOT EXISTS (SELECT 1 FROM shift_assignments c WHERE c.shift_id = a.shift_id AND c.seq = 2)
        """
    )
    op.execute("UPDATE shifts SET sessions_per_shift = 2")

    with op.batch_alter_table('shift_assignments', schema=None) as batch_op:
        batch_op.drop_constraint('ck_shift_assignments_seq', type_='check')
        batch_op.create_check_constraint('ck_shift_assignments_seq', 'seq BETWEEN 1 AND 2')

    with op.batch_alter_table('shifts', schema=None) as batch_op:
        batch_op.drop_constraint('ck_shifts_max_duration_positive', type_='check')
        batch_op.drop_constraint('ck_shifts_sessions_positive', type_='check')
        batch_op.create_check_constraint('ck_shifts_two_sessions', 'sessions_per_shift = 2')
        batch_op.drop_column('max_duration_min')
