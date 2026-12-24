"""Контрольный расчёт линейной регрессии по таблице PolyAnalyst."""

import numpy as np
import pandas as pd

from load_dataset import HERE, HORIZONS

FEATURES = ["usd_rub", "d1", "d5", "d20"]


def design(rows):
    return np.column_stack((np.ones(len(rows)), rows[FEATURES].to_numpy()))


def fit(rows, target):
    return np.linalg.lstsq(design(rows), rows[target].to_numpy(), rcond=None)[0]


def evaluate(data, h):
    target, group = f"y{h}", f"set{h}"
    train = data[data[group] == "train"]
    test = data[data[group] == "test"]
    assert train[f"date{h}"].max() <= test.date.min()
    beta = fit(train, target)
    result = pd.DataFrame({
        "h": h, "origin": test.date, "target_date": test[f"date{h}"],
        "actual": test[target], "regression": design(test) @ beta,
    })
    error = result.regression - result.actual
    result["abs_error"] = error.abs()
    result["sq_error"] = error**2
    print(f"\nh={h}, обучение {len(train)}, проверка {len(test)}. Коэффициенты:", beta)
    print(f"MAE {result.abs_error.mean():.6f}, RMSE {np.sqrt(result.sq_error.mean()):.6f}")
    print("Изменение прогноза по модулю при сдвиге признака на одно стандартное отклонение:")
    print(train[FEATURES].std() * np.abs(beta[1:]))
    print("Максимальная ошибка:", result.loc[result.abs_error.idxmax()].to_dict())

    # Только после проверки уточняем коэффициенты по всем известным ответам.
    known = data.dropna(subset=FEATURES + [target])
    last = data[data[group] == "future"]
    prediction = design(last) @ fit(known, target)
    print(f"Итоговое обучение {len(known)}, прогноз {prediction.item():.4f}")
    return result


def main():
    data = pd.read_csv(HERE / "pa_usd_rub.csv", sep=";", parse_dates=["date", "date5", "date20"])
    history = data.iloc[:len(data)*9//10]
    print(history.ma20.dropna().iloc[[0, -1]])
    print(history.residual.describe())
    results = [evaluate(data, h) for h in HORIZONS]
    pd.concat(results).to_csv(HERE / "backtest.csv", sep=";", index=False, float_format="%.8f")


if __name__ == "__main__":
    main()
