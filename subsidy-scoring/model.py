import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import LabelEncoder, MinMaxScaler
from sklearn.model_selection import train_test_split
from sklearn.metrics import classification_report
import shap
import warnings
warnings.filterwarnings('ignore')

from data_processor import check_rule_compliance

FEATURE_NAMES_RU = {
    'total_applications': 'Кол-во заявок (в базе)',
    'avg_compliance': 'Контроль целевого использования (Integrity)',
    'avg_pasture_compliance': 'Адекватность пастбищ (га/голова)',
    'avg_mortality': 'Уровень падежа (смертности)',
    'stability': 'Стабильность (частота заявок)',
    'efficiency': 'Эффективность (Сумма/Норм)',
    'direction_count': 'Разнообразие направлений',
    'subsidy_type_count': 'Разнообразие субсидий',
    'months_active': 'Месяцев активности',
    'primary_region_enc': 'Регион',
    'primary_direction_enc': 'Направление',
}


class SubsidyScoringModel:
    def __init__(self):
        self.rf_model = None
        self.explainer = None
        self.feature_cols = list(FEATURE_NAMES_RU.keys())
        self.label_encoders: dict[str, LabelEncoder] = {}
        self.scaler = MinMaxScaler()
        self.feature_names_ru = FEATURE_NAMES_RU

    # ------------------------------------------------------------------
    # Feature engineering
    # ------------------------------------------------------------------
    def _encode_categoricals(self, profiles: pd.DataFrame, fit: bool = True) -> pd.DataFrame:
        df = profiles.copy()
        for col in ['primary_region', 'primary_direction']:
            enc_col = col + '_enc'
            if fit:
                le = LabelEncoder()
                df[enc_col] = le.fit_transform(df[col].fillna('Неизвестно').astype(str))
                self.label_encoders[col] = le
            else:
                le = self.label_encoders[col]
                if col in self.label_encoders:
                    df[enc_col] = df[col].fillna('Неизвестно').astype(str).map(
                        lambda x: le.transform([x])[0] if x in le.classes_ else 0
                    )
                else:
                    df[enc_col] = 0
        return df

    def _build_X(self, profiles: pd.DataFrame) -> pd.DataFrame:
        df = profiles.copy()
        X = df[self.feature_cols].fillna(0)
        return X

    # ------------------------------------------------------------------
    # Rule-based composite score (transparent, explainable)
    # ------------------------------------------------------------------
    def _composite_score(self, profiles: pd.DataFrame) -> pd.Series:
        p = profiles.copy()

        def norm01(s: pd.Series) -> pd.Series:
            lo, hi = s.min(), s.max()
            if hi == lo:
                return pd.Series(0.5, index=s.index)
            return (s - lo) / (hi - lo)

        reliability  = p['success_rate']                             # 0-1
        compliance   = p['avg_compliance']                           # 0-1 (from rules PDF)
        stability    = norm01(p['stability'])                         # frequency of apps
        efficiency   = norm01(
            p['efficiency'].clip(
                upper=p['efficiency'].quantile(0.95)
            )
        )
        activity     = norm01(np.log1p(p['total_applications']))
        
        # New: Mortality penalty (0-1, where 1 is good, 0 is bad)
        # Low mortality (under norm) is 1.0, high mortality is 0
        mortality    = (1.0 - p['avg_mortality'].fillna(0).clip(upper=0.2) * 5).clip(lower=0)
        pasture      = p['avg_pasture_compliance'] # Using compliance_score as proxy for land sufficiency

        # Blended score with strong focus on Integrity (25%) and Pasture (15%)
        # total weights: 25+25+15+10+10+10+5 = 100
        composite = (
            reliability * 25 +  # Historical success
            compliance  * 25 +  # Integrity (Tier milk, Price limits)
            pasture     * 15 +  # Pasture loading
            stability   * 10 +  # Frequency
            mortality   * 10 +  # Biological risk
            efficiency  * 10 +  # Quota usage
            activity    * 5     # Log volume
        )
        return composite

    # ------------------------------------------------------------------
    # Training
    # ------------------------------------------------------------------
    def train(self, profiles: pd.DataFrame):
        """Train the RF model and return (final_scores, composite_scores, X)."""
        # Encode
        profiles_enc = self._encode_categoricals(profiles, fit=True)
        X = self._build_X(profiles_enc)

        # Target: producers in upper 50% composite score → "priority"
        composite = self._composite_score(profiles)
        y = (composite >= composite.median()).astype(int)

        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42, stratify=y
        )

        self.rf_model = RandomForestClassifier(
            n_estimators=150,
            max_depth=12,
            class_weight='balanced',
            random_state=42,
            n_jobs=-1,
        )
        self.rf_model.fit(X_train, y_train)

        print("[Model] Classification report:")
        print(classification_report(y_test, self.rf_model.predict(X_test)))

        # SHAP explainer (tree-based, fast)
        self.explainer = shap.TreeExplainer(self.rf_model)

        # Final blended score: 50% ML probability + 50% rule-based
        ml_proba = self.rf_model.predict_proba(X)[:, 1]          # 0-1
        comp_norm = composite / 100                                # 0-1

        final_scores = (ml_proba * 0.5 + comp_norm * 0.5) * 100   # 0-100

        return final_scores.values, composite.values, X, profiles_enc

    # ------------------------------------------------------------------
    # SHAP for individual producer
    # ------------------------------------------------------------------
    def get_shap_explanation(self, X_row: pd.DataFrame) -> dict:
        """Return SHAP values mapped to Russian feature names."""
        sv = self.explainer.shap_values(X_row)
        # For binary classifier SHAP returns list [neg_class_array, pos_class_array]
        # or a single 3D array (n_samples, n_features, n_classes) depending on version
        if isinstance(sv, list):
            # Class 1 (positive) values
            vals = sv[1]
        elif len(sv.shape) == 3:
            # SHAP 0.45+ output (samples, features, classes)
            vals = sv[:, :, 1]
        else:
            vals = sv

        # Ensure we have a 1D array for the single row
        if len(vals.shape) > 1:
            vals = vals.flatten()

        raw = dict(zip(self.feature_cols, vals.tolist()))
        # Translate keys and round
        return {self.feature_names_ru.get(k, k): round(float(v), 4) for k, v in raw.items()}

    # ------------------------------------------------------------------
    # Score a brand-new application
    # ------------------------------------------------------------------
    def score_new_application(self, params: dict) -> tuple[float, dict]:
        """
        params keys (all optional):
          region, direction, norm, amount,
          total_applications, success_rate
        """
        norm_val   = float(params.get('norm', 10000))
        amount_val = float(params.get('amount', 0))
        
        # Estimate compliance for the new application
        dummy_row = {
            'amount': amount_val,
            'norm': norm_val,
            'subsidy_name': params.get('direction', '') # direction is often used as a proxy
        }
        compliance_val = check_rule_compliance(dummy_row)

        row = {
            'total_applications':  float(params.get('total_applications', 1)),
            'avg_compliance':      compliance_val,
            'avg_pasture_compliance': compliance_val, # Using compliance as proxy
            'avg_mortality':       float(params.get('mortality_rate', 0.01)),
            'pasture_area':        float(params.get('pasture_area', 100)),
            'animal_count':        float(params.get('animal_count', 10)),
            'stability':           float(params.get('total_applications', 1)) / 1.0,
            'success_rate':        float(params.get('success_rate', 0.5)),
            'efficiency':          amount_val / max(norm_val, 1),
            'direction_count':     1.0,
            'subsidy_type_count':  1.0,
            'months_active':       0.0,
            'primary_region_enc':  0.0,
            'primary_direction_enc': 0.0,
        }

        # Encode known categoricals
        for src, col in [('region', 'primary_region'), ('direction', 'primary_direction')]:
            if src in params and col in self.label_encoders:
                le = self.label_encoders[col]
                val = str(params[src])
                row[col + '_enc'] = float(le.transform([val])[0]) if val in le.classes_ else 0.0

        X_row = pd.DataFrame([row])[self.feature_cols]
        
        # Calculate scores using both ML and updated Composite logic
        ml_proba = float(self.rf_model.predict_proba(X_row)[:, 1][0])
        
        # For composite, we need to pass a single-row dataframe but _composite_score expects profiles
        # Simplified composite for new app:
        comp_score = (
            row['success_rate'] * 30 +
            row['avg_compliance'] * 25 +
            min(row['stability'] / 5, 1.0) * 20 +
            min(row['efficiency'], 1.0) * 15 +
            0.1 * 10
        )
        
        final_score = (ml_proba * 0.5 + (comp_score / 100) * 0.5) * 100
        shap_vals = self.get_shap_explanation(X_row)

        return round(final_score, 1), shap_vals
