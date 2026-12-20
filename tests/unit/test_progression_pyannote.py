from pathlib import Path

from core.diarization import diarize


def test_les_lots_pyannote_poussent_un_progres_croissant() -> None:
    class Annotation:
        @staticmethod
        def itertracks(*, yield_label):
            assert yield_label
            return iter(())

    def pipeline(_fichier, *, hook):
        for etape in ("segmentation", "embeddings"):
            for lot in range(1, 4):
                hook(etape, None, total=3, completed=lot, file={})
        hook("discrete_diarization", None, file={})
        return Annotation()

    fractions = []
    diarize(Path("synthese.wav"), None, pipe=pipeline, progress=lambda fraction, _message: fractions.append(fraction))

    assert fractions[0] == 0.05 and fractions[-1] == 1.0
    assert len(fractions) == 10
    assert all(avant < apres for avant, apres in zip(fractions, fractions[1:]))
