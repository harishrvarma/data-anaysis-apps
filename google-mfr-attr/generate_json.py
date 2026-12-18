import pandas as pd
import json

primary = pd.read_csv('input/primary.csv', usecols=['web_id', 'identifier', 'brand', 'product_name', 'description', 'attributes'])
secondary = pd.read_csv('input/secondary.csv', usecols=['brand', 'identifier', 'field_code', 'value'])

# output/primary.csv
def build_google_json(row):
    data = json.loads(row['attributes'])
    data['description'] = row['description']
    data['product_name'] = row['product_name']
    return json.dumps(data)

out_primary = primary[['brand', 'identifier', 'web_id']].copy()
out_primary['google_json'] = primary.apply(build_google_json, axis=1)
out_primary.to_csv('output/primary.csv', index=False)

# web_id lookup from primary
web_id_map = primary.drop_duplicates('identifier').set_index('identifier')['web_id']

# output/secondary.csv
def build_mfr_json(group):
    return json.dumps(dict(zip(group['field_code'], group['value'])))

out_secondary = (
    secondary.groupby(['brand', 'identifier'])
    .apply(build_mfr_json, include_groups=False)
    .reset_index(name='mfr_json')
)
out_secondary.insert(2, 'web_id', out_secondary['identifier'].map(web_id_map))
out_secondary.to_csv('output/secondary.csv', index=False)

print(f"primary rows: {len(out_primary)}, secondary rows: {len(out_secondary)}")
