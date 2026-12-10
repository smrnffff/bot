from itertools import permutations
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

FOLDER = Path(__file__).resolve().parent
COUNTS = ["residents", "nonresidents"]


def prepare_data():
    data = pd.read_csv(FOLDER / "patent_applications.csv")
    for column in COUNTS:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    data = data.dropna(subset=["country", "year", *COUNTS])
    data = data[data["year"].eq(2024) & data[COUNTS].ge(0).all(axis=1)]
    return data.drop_duplicates(subset=["country", "year"])


def correlation_test(data):
    # Корреляция Спирмена равна корреляции Пирсона между рангами.
    ranks = data[COUNTS].rank()
    observed = ranks.corr().iloc[0, 1]

    first = ranks["residents"].to_numpy()
    second = ranks["nonresidents"].to_numpy()
    first = first - first.mean()
    second = second - second.mean()
    variants = np.array(list(permutations(second)))
    correlations = (variants @ first) / (np.linalg.norm(first) * np.linalg.norm(second))
    p_value = np.mean(np.abs(correlations) >= abs(observed) - 1e-12)
    return observed, p_value


def draw_plot(data):
    figure, axes = plt.subplots(figsize=(8, 5))
    axes.scatter(data["residents"], data["nonresidents"], color="#245e91")
    offsets = {"United States": (-79, 7), "Viet Nam": (11, 19), "Thailand": (-2, 12)}
    for row in data.itertuples():
        axes.annotate(
            row.country, (row.residents, row.nonresidents),
            xytext=offsets.get(row.country, (6, 6)), textcoords="offset points",
        )
    axes.set_xscale("symlog", linthresh=1)
    axes.set_yscale("symlog", linthresh=1)
    axes.set_xlabel("Заявки резидентов")
    axes.set_ylabel("Заявки нерезидентов")
    axes.set_title("Патентные заявки по странам, 2024 год")
    axes.grid(alpha=0.25)
    figure.tight_layout()
    figure.savefig(FOLDER / "patent_applications.png", dpi=160)
    plt.close(figure)


def main():
    data = prepare_data()
    correlation, p_value = correlation_test(data)
    print(data.to_string(index=False))
    print(f"n = {len(data)}, rho = {correlation:.4f}, p = {p_value:.4f}")
    if p_value < 0.05:
        print("Нулевая гипотеза отвергается на уровне 0.05.")
    else:
        print("Оснований отвергнуть нулевую гипотезу на уровне 0.05 нет.")
    draw_plot(data)


if __name__ == "__main__":
    main()
