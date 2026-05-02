import sys
sys.stdout.reconfigure(encoding='utf-8')

import pandas as pd
import warnings
warnings.filterwarnings('ignore')

file = r'c:\Users\user\Desktop\Gov Cases\Выгрузка по выданным субсидиям 2025 год (обезлич).xlsx'

# header is at row index 4
df = pd.read_excel(file, sheet_name='Page 1', header=4)
print(f'Размер датасета: {df.shape[0]} строк x {df.shape[1]} колонок')
print()
print('=== КОЛОНКИ ===')
for col in df.columns:
    non_null = df[col].dropna()
    sample = str(non_null.iloc[0]) if len(non_null) > 0 else 'пусто'
    print(f'  "{col}" ({df[col].dtype})')
    print(f'    Пример: {sample[:100]}')
    print(f'    Непустых: {len(non_null)}/{len(df)}')
    if df[col].dtype == 'object':
        unique_count = df[col].nunique()
        print(f'    Уникальных значений: {unique_count}')
        if unique_count <= 20:
            print(f'    Значения: {list(df[col].dropna().unique()[:20])}')
    else:
        print(f'    Min: {df[col].min()}, Max: {df[col].max()}, Mean: {df[col].mean():.2f}')
    print()

print()
print('=== ПЕРВЫЕ 5 СТРОК ===')
print(df.head(5).to_string())
