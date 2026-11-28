
import pandas as pd
import json
import os
import glob

def excel_to_json(input_file, output_file=None):
    try:
        if not os.path.exists(input_file):
            print(f"File not found: {input_file}")
            return

        # Read all Excel sheets
        sheets = pd.read_excel(input_file, sheet_name=None)

        data = {}

        for sheet_name, df in sheets.items():

            # Convert missing values (NaN, NaT) to None
            df = df.astype(object).where(pd.notna(df), None)

            # Convert sheet into list of dictionaries
            data[sheet_name] = df.to_dict(orient="records")

        # Generate output filename
        if output_file is None:
            output_file = os.path.splitext(input_file)[0] + ".json"

        # Save valid JSON
        with open(output_file, "w", encoding="utf-8") as json_file:
            json.dump(
                data,
                json_file,
                indent=4,
                ensure_ascii=False,
                allow_nan=False,
                default=str
            )

        print(f"Successfully converted: {input_file}")
        print(f"JSON saved: {output_file}")

    except Exception as e:
        print(f"Error converting {input_file}: {e}")


if __name__ == "__main__":

    # Find all Excel files in current folder
    excel_files = glob.glob("*.xlsx") + glob.glob("*.xls")

    if not excel_files:
        print("No Excel files found!")

    else:
        for file in excel_files:
            print(f"\nProcessing: {file}")
            excel_to_json(file)
