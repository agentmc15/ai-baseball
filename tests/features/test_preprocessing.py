from datetime import datetime, timezone
from baseball_forecast.features import FeatureObservation, FoldPreprocessor, build_asof_features

UTC=timezone.utc; SHA="b"*64
def row(pid,value): return FeatureObservation(observation_id=pid,person_id=pid,event_at=datetime(2020,1,1,tzinfo=UTC),retrieved_at=datetime(2026,1,1,tzinfo=UTC),source_snapshot_sha256=SHA,source_vintage="retrospective",values={"plate_appearances":value},role="r")

def test_preprocessing_is_fit_only_on_training_population():
    train=build_asof_features([row("a",1),row("b",3)],cutoff=datetime(2020,12,31,tzinfo=UTC))
    evaluate=build_asof_features([row("z",100)],cutoff=datetime(2020,12,31,tzinfo=UTC))
    fit=FoldPreprocessor.fit(train,preregistration_sha256="a"*64,fold_id="f",
        fit_cutoff=datetime(2020,12,31,tzinfo=UTC),population_sha256="b"*64)
    assert fit.numeric_means=={"plate_appearances":2.0}
    assert fit.fitted_row_ids==tuple(r.row_id for r in train)
    assert fit.transform(evaluate)[0]["plate_appearances"]==98
