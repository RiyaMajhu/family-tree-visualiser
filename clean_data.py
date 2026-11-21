import pandas as pd

FILE = "data/FamilyTree.xlsx"


def clean_text(col):
    # remove extra spaces from text columns, leave other columns alone
    if pd.api.types.is_object_dtype(col) or pd.api.types.is_string_dtype(col):
        return col.str.strip()
    return col


def load_clean_data():
    # ---------- people ----------
    people = pd.read_excel(FILE, sheet_name="People")
    people = people.apply(clean_text)

    # turn the years into whole numbers (blank if missing or not a number)
    for col in ["Birth", "Death", "Marriage"]:
        people[col] = pd.to_numeric(people[col], errors="coerce").astype("Int64")

    # ---------- families ----------
    families = pd.read_excel(FILE, sheet_name="Families")
    families = families.apply(clean_text)

    # every column after Family, Father and Mother is a child column
    child_cols = families.columns[3:]

    # make a list of (family, child) pairs, one for each child in each family
    child_rows = []
    for index, row in families.iterrows():
        for col in child_cols:
            child = row[col]
            if pd.notna(child):
                child_rows.append({"Family": row["Family"], "Child": child})
    children = pd.DataFrame(child_rows)

    # the families table only needs these three columns now
    families = families[["Family", "Father", "Mother"]]

    return people, families, children


if __name__ == "__main__":
    people, families, children = load_clean_data()

    people_ids = set(people["Id"])
    family_ids = set(families["Family"])

    # count any IDs that point to someone or something that doesn't exist
    missing_fathers = 0
    missing_mothers = 0
    for index, row in families.iterrows():
        if pd.notna(row["Father"]) and row["Father"] not in people_ids:
            missing_fathers += 1
        if pd.notna(row["Mother"]) and row["Mother"] not in people_ids:
            missing_mothers += 1

    missing_children = 0
    for index, row in children.iterrows():
        if row["Child"] not in people_ids:
            missing_children += 1

    missing_parent_fams = 0
    for index, row in people.iterrows():
        if pd.notna(row["Parents"]) and row["Parents"] not in family_ids:
            missing_parent_fams += 1

    print(len(people), "people,", len(families), "families,", len(children), "parent-child links")
    print("Fathers not found:", missing_fathers)
    print("Mothers not found:", missing_mothers)
    print("Children not found:", missing_children)
    print("Parents families not found:", missing_parent_fams)