import pandas as pd
import numpy as np
import os
from datetime import datetime, timedelta

def generate_data(output_path, n_producers=150):
    regions = [
        "область Жетісу", "Алматинская область", "Туркестанская область", 
        "Костанайская область", "Северо-Казахстанская область", "Жамбылская область"
    ]
    directions = [
        "Субсидирование затрат по искусственному осеменению",
        "Субсидирование мясного скотоводства",
        "Субсидирование производства молока",
        "Субсидирование племенного дела"
    ]
    statuses = ["Исполнена", "Одобрена", "Отклонена", "Отозвано"]
    
    apps = []
    serial = 50000
    
    for p_id in range(1, n_producers + 1):
        # Create a specific "profile" for each producer to ensure variety
        # Type: 0: Excellent, 1: Medium, 2: Risky/Low
        p_type = np.random.choice([0, 1, 2], p=[0.3, 0.5, 0.2])
        producer_id = f"PROD_{100000 + p_id}"
        region = np.random.choice(regions)
        direction = np.random.choice(directions)
        
        # Number of applications for this producer
        n_apps = np.random.randint(1, 15) if p_type != 0 else np.random.randint(5, 25)
        
        for _ in range(n_apps):
            serial += 1
            date = datetime(2025, 1, 1) + timedelta(days=np.random.randint(0, 90))
            
            # Application parameters based on type
            if p_type == 0: # Excellent
                status = np.random.choice(["Исполнена", "Одобрена"], p=[0.8, 0.2])
                norm = np.random.choice([15000, 260000, 350000])
                amount = norm * np.random.uniform(0.9, 1.1)
            elif p_type == 1: # Medium
                status = np.random.choice(statuses, p=[0.5, 0.2, 0.2, 0.1])
                norm = np.random.choice([15000, 260000, 350000])
                amount = norm * np.random.uniform(0.6, 2.5) # Some outside norms
            else: # Risky
                status = np.random.choice(statuses, p=[0.2, 0.1, 0.5, 0.2])
                norm = np.random.choice([15000, 260000, 350000])
                amount = norm * np.random.uniform(0.2, 5.0) # Often extreme
            
            apps.append({
                'serial': serial,
                'date': date.strftime('%d.%m.%Y %H:%M:%S'),
                'u2': np.nan, 'u3': np.nan,
                'region': region,
                'akimat': f'Акимат {region}',
                'producer_id': producer_id,
                'direction': direction,
                'subsidy_name': direction + " (тип " + str(np.random.randint(1, 3)) + ")",
                'status': status,
                'norm': norm,
                'amount': int(amount),
                'district': f'Район {np.random.randint(1, 5)}'
            })
    
    df = pd.DataFrame(apps)
    
    # Create the Excel with the same format (4 rows skip)
    # We will just write starting from row 0 and add empty rows later if needed
    # but the simplest fix for data_processor is to just provide headers as expected.
    
    # Create empty header rows for standard processing
    empty_df = pd.DataFrame([[""] * len(df.columns)] * 4, columns=df.columns)
    final_df = pd.concat([empty_df, df], ignore_index=True)
    
    with pd.ExcelWriter(output_path, engine='xlsxwriter') as writer:
        final_df.to_excel(writer, index=False, sheet_name='Page 1')
    
    print(f"Generated {len(df)} applications for {n_producers} producers at {output_path}")

if __name__ == "__main__":
    out = 'c:/Users/user/Desktop/Gov Cases/subsidy-scoring/data/subsidies_2025_diverse.xlsx'
    os.makedirs(os.path.dirname(out), exist_ok=True)
    generate_data(out)
