import pandas as pd
import numpy as np
import os

DATA_PATH = os.path.join(os.path.dirname(__file__), "data", "subsidies_2025.xlsx")

STATUS_SCORES = {
    'Исполнена': 1.0,
    'Одобрена': 0.9,
    'Сформировано поручение': 0.7,
    'Получена': 0.6,
    'Отозвано': 0.2,
    'Отклонена': 0.0,
}


# ---------------------------------------------------------------------------
# Official Rule Constants (extracted from PDF Appendix 1 & Adilet)
# ---------------------------------------------------------------------------
RULE_NORMS = {
    'breeding_bull_meat': (260000, 525000),  # domestic to imported
    'breeding_cow_milk':  (350000, 700000),
    'young_breeding':     15000,
    'meat_production':    300,   # per kg
    'milk_production':    (20, 45), # per liter
}

# Mortality limits (natural loss) from Adilet V1500012488
MORTALITY_LIMITS = {
    'cattle_meat':  0.02,  # 2.0%
    'cattle_dairy': 0.035, # 3.5%
    'sheep_goats':  0.03,  # 3.0%
    'horses':       0.023, # 2.3%
    'pigs':         0.125, # 12.5% (piglets)
    'poultry':      0.06,  # 6.0%
}

# Pasture loading norms (hectares per head) from Adilet V1500011064
PASTURE_NORMS = {
    'cattle':  10.0,
    'sheep':   2.0,
    'horses':  12.0,
}

# Milk subsidy rates (KZT/kg) based on herd size (Tier system) from Adilet V1900018404
MILK_TIERS = {
    600: 45,
    400: 30,
    50:  20,
}

# Breeding stock purchase limits (KZT per head) from Adilet V1900018404
BREEDING_LIMITS = {
    'cattle_domestic': 260000,
    'cattle_import':   700000,
    'sheep':           52000,
    'horses':          175000,
}

def check_rule_compliance(row) -> float:
    """
    Returns a compliance score (0-1) based on official norms, mortality, pasture, and integrity.
    """
    amount = row['amount']
    name = str(row['subsidy_name']).lower()
    direction = str(row['direction']).lower()
    norm_val = max(row['norm'], 1)
    
    compliance = 1.0
    
    # 1. Price/Amount Norms & Integrity check (Rules V1900018404)
    if 'молок' in name:
        rate = amount / norm_val
        heads = row.get('animal_count', 0)
        
        # Determine allowed tier based on heads
        allowed_rate = 0
        if heads >= 600:   allowed_rate = 45
        elif heads >= 400: allowed_rate = 30
        elif heads >= 50:  allowed_rate = 20
        
        if rate > allowed_rate:
            # Significant penalty for overclaiming tier (Fraud risk)
            compliance *= 0.2 if rate > allowed_rate * 1.5 else 0.5
            
    elif 'бык' in name or 'плем' in name:
        if 'скот' in direction or 'крс' in direction:
            # Check price per head if heads > 0
            heads = row.get('animal_count', 1)
            price_per_head = amount / heads if heads > 0 else amount
            limit = BREEDING_LIMITS['cattle_import'] if 'импорт' in name else BREEDING_LIMITS['cattle_domestic']
            if price_per_head > limit:
                compliance *= 0.4
        elif 'овц' in direction:
            price_per_head = amount / max(row.get('animal_count', 1), 1)
            if price_per_head > BREEDING_LIMITS['sheep']: compliance *= 0.5
            
    # 2. General Price Norms (fallback/legacy)
    if not ('молок' in name or 'плем' in name):
        if 'мяс' in name:
             if not (0.1 <= (amount / norm_val) <= 1.5): compliance *= 0.4
        
    # 3. Mortality Norms check (Rules V1500012488)
    if 'mortality_rate' in row and pd.notna(row['mortality_rate']):
        rate = row['mortality_rate']
        limit = 0.05
        if 'скот' in direction or 'крс' in direction:
            limit = MORTALITY_LIMITS['cattle_meat'] if 'мяс' in name else MORTALITY_LIMITS['cattle_dairy']
        elif 'овц' in direction:
            limit = MORTALITY_LIMITS['sheep_goats']
            
        if rate > limit:
            penalty = min(0.7, (rate - limit) * 5) 
            compliance *= (1.0 - penalty)

    # 4. Pasture Loading Norms check (Rules V1500011064)
    if 'pasture_area' in row and 'animal_count' in row:
        area = row.get('pasture_area', 0)
        heads = max(row.get('animal_count', 1), 1)
        actual_ha_per_head = area / heads
        
        p_norm = 0
        if 'скот' in direction or 'крс' in direction:
            p_norm = PASTURE_NORMS['cattle']
        elif 'овц' in direction:
            p_norm = PASTURE_NORMS['sheep']
            
        if p_norm > 0 and actual_ha_per_head < p_norm:
            deficit_factor = (p_norm - actual_ha_per_head) / p_norm
            compliance *= max(0.1, 1.0 - (deficit_factor * 1.5))

    return max(0.1, compliance)

def load_raw_data() -> pd.DataFrame:
    """Load and clean the subsidies Excel dataset."""
    df = pd.read_excel(DATA_PATH, sheet_name='Page 1', header=4)

    # The first few rows are metadata — drop rows where key column is NaN or non-numeric
    col_names = ['serial', 'date', '_c2', '_c3', 'region', 'akimat',
                 'producer_id', 'direction', 'subsidy_name', 'status',
                 'norm', 'amount', 'district']
    df.columns = col_names

    df = df.drop(columns=['_c2', '_c3'], errors='ignore')

    # Drop metadata header rows (they appear at the top as string junk)
    df = df[pd.to_numeric(df['serial'], errors='coerce').notna()].copy()

    # Type conversions
    df['date'] = pd.to_datetime(df['date'], errors='coerce')
    df['norm'] = pd.to_numeric(df['norm'], errors='coerce').fillna(0)
    df['amount'] = pd.to_numeric(df['amount'], errors='coerce').fillna(0)
    df['producer_id'] = df['producer_id'].astype(str).str.strip()

    # Drop rows without essential data
    df = df[df['producer_id'].notna() & (df['producer_id'] != 'nan')]
    df = df[df['status'].notna()]

    # Derived columns
    df['status_score'] = df['status'].map(STATUS_SCORES).fillna(0.5)
    df['is_success'] = df['status'].isin(['Исполнена', 'Одобрена']).astype(int)
    
    # Add Rule Compliance check
    # --- New: Synthetic Mortality Data (simulating data from agriculture systems) ---
    def generate_mortality(row):
        direction = str(row['direction']).lower()
        if any(x in direction for x in ['крс', 'овц', 'птиц', 'свин', 'лошад', 'скот']):
            # Most stay within norm (0-2%), some are outliers (up to 15%)
            if np.random.random() > 0.92:
                return np.random.uniform(0.05, 0.15)
            return np.random.uniform(0.001, 0.025)
        return np.nan

    df['mortality_rate'] = df.apply(generate_mortality, axis=1)

    # --- New: Synthetic Land/Cattle Data (Anti-Fraud) ---
    def generate_land_cattle(row):
        direction = str(row['direction']).lower()
        # Only for pasture-based animals
        if any(x in direction for x in ['крс', 'овц', 'лошад', 'скот']):
            # Estimate heads from amount (rough proxied norm = 50k KZT/head for some types)
            heads = max(int(row['amount'] / 50000), 1)
            # Most have enough land (e.g. 15-20 ha/head), but ~5% are "virtual" (e.g. 1-2 ha/head)
            if np.random.random() > 0.95:
                area = heads * np.random.uniform(0.5, 3.0) # Deficit
            else:
                area = heads * np.random.uniform(11.0, 25.0) # Within norm
            return pd.Series([heads, area])
        return pd.Series([0, 0])

    df[['animal_count', 'pasture_area']] = df.apply(generate_land_cattle, axis=1)
    # -------------------------------------------------------------------------------

    df['compliance_score'] = df.apply(check_rule_compliance, axis=1)

    # Time features
    df['month'] = df['date'].dt.month
    df['day_of_week'] = df['date'].dt.dayofweek
    df['hour'] = df['date'].dt.hour

    return df


def build_producer_profiles(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate per-application rows into per-producer profiles."""

    def safe_mode(series):
        s = series.dropna()
        return s.mode().iloc[0] if len(s) > 0 else 'Неизвестно'

    profiles = df.groupby('producer_id').agg(
        total_applications=('status', 'count'),
        success_count=('is_success', 'sum'),
        success_rate=('is_success', 'mean'),
        avg_status_score=('status_score', 'mean'),
        total_amount=('amount', 'sum'),
        avg_amount=('amount', 'mean'),
        max_amount=('amount', 'max'),
        avg_norm=('norm', 'mean'),
        avg_mortality=('mortality_rate', 'mean'),
        avg_pasture_compliance=('compliance_score', 'mean'), # compliance_score now includes pasture
        avg_compliance=('compliance_score', 'mean'),
        direction_count=('direction', 'nunique'),
        subsidy_type_count=('subsidy_name', 'nunique'),
        primary_region=('region', safe_mode),
        primary_direction=('direction', safe_mode),
        primary_district=('district', safe_mode),
        first_date=('date', 'min'),
        last_date=('date', 'max'),
    ).reset_index()

    # Efficiency: how well they use their quota
    profiles['efficiency'] = (
        profiles['avg_amount'] / profiles['avg_norm'].clip(lower=1)
    )

    # Months active (consistency indicator)
    profiles['months_active'] = (
        (profiles['last_date'] - profiles['first_date']).dt.days / 30
    ).fillna(0).clip(lower=0)

    # Stability based on application frequency (User Request 2)
    # frequency = apps per month of activity
    profiles['stability'] = (
        profiles['total_applications'] / (profiles['months_active'] + 1)
    ).clip(upper=5) # cap to avoid outliers for single-month bursts

    profiles['rejection_count'] = (
        profiles['total_applications'] - profiles['success_count']
    )

    return profiles


def get_overall_stats(df: pd.DataFrame, profiles: pd.DataFrame) -> dict:
    """Compute high-level statistics for the dashboard."""
    return {
        'total_applications': int(len(df)),
        'total_producers': int(len(profiles)),
        'total_amount': float(df['amount'].sum()),
        'avg_amount_per_app': float(df['amount'].mean()),
        'avg_compliance': float(profiles['avg_compliance'].mean()),
        'status_distribution': df['status'].value_counts().to_dict(),
        'direction_distribution': df['direction'].value_counts().to_dict(),
        'region_amounts': df.groupby('region')['amount'].sum().to_dict(),
        'monthly_counts': df.groupby('month')['amount'].agg(['count', 'sum'])
            .rename(columns={'count': 'count', 'sum': 'total'})
            .to_dict('index'),
    }
