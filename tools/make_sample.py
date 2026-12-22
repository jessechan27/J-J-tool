"""產生範例臨床資料 sample_data/demo_clinical.csv（含各種缺失型態，用來示範健檢與清理）。"""
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "sample_data", "demo_clinical.csv")


def make(path=OUT, n=320, seed=1210):
    rng = np.random.default_rng(seed)
    age = np.clip(rng.normal(62, 11, n), 25, 90).round()
    sex = rng.choice(["Male", "Female"], n, p=[0.55, 0.45])
    group = rng.choice(["Treatment", "Control"], n)
    trt = (group == "Treatment").astype(int)
    stage = rng.choice(["I", "II", "III", "IV"], n, p=[0.25, 0.32, 0.28, 0.15])
    st = pd.Series(stage).map({"I": 0, "II": 1, "III": 2, "IV": 3}).to_numpy()
    smoking = rng.choice(["Never", "Former", "Current"], n, p=[0.5, 0.3, 0.2])
    diabetes = (rng.random(n) < 0.18 + 0.004 * (age - 60)).astype(int)
    bmi = rng.normal(24.8, 3.8, n).round(1)
    sbp = (rng.normal(128, 14, n) + 0.45 * (age - 60) + 6 * diabetes).round()
    chol = rng.normal(198, 34, n).round()
    crp = np.exp(rng.normal(0.8 + 0.35 * st, 0.8, n)).round(2)
    biomarker = (rng.normal(2.0 + 0.9 * st, 1.0, n)).round(2)
    # 重複量數（治療組分數下降較多）
    base = rng.normal(60, 10, n)
    subj = rng.normal(0, 6, n)
    w = {}
    for k, t in enumerate([0, 4, 8, 12]):
        w[f"score_week{t}"] = (base + subj - (2.5 + 2.2 * trt) * k + rng.normal(0, 4, n)).round(1)
    # 評分者一致性
    tumor_r1 = np.clip(rng.normal(32 + 6 * st, 9, n), 5, None).round(1)
    tumor_r2 = (tumor_r1 + rng.normal(0.8, 2.6, n)).round(1)
    grade_r1 = np.clip(np.round(st * 0.7 + rng.normal(1.2, 0.6, n)), 1, 3).astype(int)
    grade_r2 = np.where(rng.random(n) < 0.8, grade_r1, rng.integers(1, 4, n))
    # 二元反應（邏輯斯）
    lp = -0.6 + 1.0 * trt - 0.03 * (age - 60) - 0.35 * st + 0.4 * (sex == "Female")
    response = (rng.random(n) < 1 / (1 + np.exp(-lp))).astype(int)
    # 存活（Weibull，治療組風險較低）
    lin = 0.45 * st + 0.025 * (age - 60) - 0.55 * trt + 0.3 * diabetes
    T = (rng.weibull(1.3, n) * 48 * np.exp(-lin / 1.3)).round(1)
    C = rng.uniform(12, 72, n).round(1)
    time = np.minimum(T, C)
    death = (T <= C).astype(int)
    visits = rng.poisson(np.exp(0.6 + 0.25 * st + 0.4 * diabetes))

    df = pd.DataFrame({
        "patient_id": [f"P{i:04d}" for i in range(1, n + 1)],
        "age": age.astype(int), "sex": sex, "group": group, "stage": stage, "smoking": smoking, "diabetes": diabetes,
        "bmi": bmi, "sbp": sbp.astype(int), "cholesterol": chol.astype(int), "crp": crp, "biomarker": biomarker,
        **w, "tumor_size_r1": tumor_r1, "tumor_size_r2": tumor_r2, "grade_r1": grade_r1, "grade_r2": grade_r2,
        "response": response, "hospital_visits": visits, "time_months": time, "death": death,
        "notes": "",
    }).astype(object)
    # ---- 製造缺失 ----
    def put(col, mask, tokens=("",)):
        idx = np.where(mask)[0]
        for i in idx:
            df.at[i, col] = tokens[rng.integers(0, len(tokens))]
    put("bmi", rng.random(n) < 0.04, ("", "NA"))                                     # MCAR
    put("cholesterol", rng.random(n) < 0.03 + 0.012 * np.clip(age - 50, 0, None), ("", "NA", "."))  # MAR（年齡）
    put("crp", rng.random(n) < 0.06 + 0.07 * st, ("", "N/A"))                        # MAR（分期）
    put("smoking", rng.random(n) < 0.08, ("", "NA", "?", "unknown?"))
    put("score_week12", rng.random(n) < 0.08 + 0.004 * np.clip(w["score_week8"] - 45, 0, None), ("",))  # 中途退出
    put("score_week8", rng.random(n) < 0.05, ("",))
    put("biomarker", rng.random(n) < 0.03, ("<0.1", "N/A", "pending"))
    sent_idx = rng.choice(n, 5, replace=False)
    for i in sent_idx:
        df.at[i, "sbp"] = -999
    put("time_months", rng.random(n) < 0.015, ("",))
    put("death", rng.random(n) < 0.01, ("",))
    notes_mask = rng.random(n) < 0.3
    df.loc[~notes_mask, "notes"] = ""
    df.loc[notes_mask, "notes"] = rng.choice(["follow-up OK", "lost contact", "allergy", "moved"], notes_mask.sum())
    # 重複列
    dup = df.iloc[rng.choice(n, 6, replace=False)]
    df = pd.concat([df, dup], ignore_index=True)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


if __name__ == "__main__":
    print("written:", make())
