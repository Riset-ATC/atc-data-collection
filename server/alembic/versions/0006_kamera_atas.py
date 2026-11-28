"""kamera atas: segmen rekaman dicatat per kamera (wajah/atas)

Tiap meja kini punya dua kamera (28/11): `wajah` (path `<meja>`, dengan mic) dan `atas`
(path `<meja>_atas`, menyorot mouse/keyboard, tanpa audio). Segmen lama semuanya kamera wajah.

- `recording_segments`: kolom baru `camera` (NOT NULL, bawaan `'wajah'`) + CHECK nilainya.
- Menolak berjalan bila ada shift yang sedang merekam/menghentikan (update.sh juga menolak).

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-28 17:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0006'
down_revision: Union[str, Sequence[str], None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _guard_not_recording(direction: str) -> None:
    busy = op.get_bind().execute(
        sa.text("SELECT shift_id FROM shifts WHERE status IN ('recording', 'stopping')")
    ).scalars().all()
    if busy:
        raise RuntimeError(
            f"Migrasi 0006 ({direction}) ditolak: shift {', '.join(busy)} sedang merekam/menghentikan. "
            "Hentikan shift dari dashboard dulu."
        )


def upgrade() -> None:
    """Upgrade schema."""
    _guard_not_recording('upgrade')
    with op.batch_alter_table('recording_segments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('camera', sa.String(length=16), server_default='wajah', nullable=False))
        batch_op.create_check_constraint('ck_recording_segments_camera', "camera IN ('wajah', 'atas')")


def downgrade() -> None:
    """Downgrade schema."""
    _guard_not_recording('downgrade')
    bind = op.get_bind()
    top = bind.execute(sa.text("SELECT COUNT(*) FROM recording_segments WHERE camera != 'wajah'")).scalar()
    if top:
        raise RuntimeError(
            f"Downgrade 0006 ditolak: ada {top} segmen kamera atas yang tidak bisa diwakili model lama."
        )
    with op.batch_alter_table('recording_segments', schema=None) as batch_op:
        batch_op.drop_constraint('ck_recording_segments_camera', type_='check')
        batch_op.drop_column('camera')
