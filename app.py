import psycopg
from psycopg.rows import dict_row
from flask import Flask, jsonify, render_template, request
from db_config import DB_SETTINGS

app = Flask(__name__)


def get_connection():
    # **DB_SETTINGS passes in everything from db_config.py (host, password etc.)
    # dict_row means each row comes back like {"id": ..., "forenames": ...}
    return psycopg.connect(**DB_SETTINGS, row_factory=dict_row)


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/person/<person_id>")
def person(person_id):
    with get_connection() as conn:
        cur = conn.cursor()

        # the person themselves
        cur.execute("SELECT * FROM people WHERE id = %s", (person_id,))
        me = cur.fetchone()
        if me is None:
            return jsonify({"error": "Person not found"}), 404

        # the family they were born into, and their parents
        cur.execute("""
            SELECT f.id, f.father_id, f.mother_id
            FROM family_children fc
            JOIN families f ON f.id = fc.family_id
            WHERE fc.child_id = %s
        """, (person_id,))
        birth_family = cur.fetchone()

        parents = []
        siblings = []
        if birth_family:
            cur.execute(
                "SELECT * FROM people WHERE id IN (%s, %s)",
                (birth_family["father_id"], birth_family["mother_id"]),
            )
            parents = cur.fetchall()

            cur.execute("""
                SELECT p.* FROM family_children fc
                JOIN people p ON p.id = fc.child_id
                WHERE fc.family_id = %s AND p.id <> %s
                ORDER BY p.birth
            """, (birth_family["id"], person_id))
            siblings = cur.fetchall()

        # every family where this person is a parent (one per partner)
        cur.execute(
            "SELECT * FROM families WHERE father_id = %s OR mother_id = %s",
            (person_id, person_id),
        )
        partnerships = []
        for fam in cur.fetchall():
            if fam["father_id"] == person_id:
                partner_id = fam["mother_id"]
            else:
                partner_id = fam["father_id"]

            partner = None
            if partner_id:
                cur.execute("SELECT * FROM people WHERE id = %s", (partner_id,))
                partner = cur.fetchone()

            cur.execute("""
                SELECT p.* FROM family_children fc
                JOIN people p ON p.id = fc.child_id
                WHERE fc.family_id = %s
                ORDER BY p.birth
            """, (fam["id"],))
            children = cur.fetchall()

            partnerships.append({"family": fam["id"], "partner": partner, "children": children})

    return jsonify({
        "person": me,
        "parents": parents,
        "siblings": siblings,
        "partnerships": partnerships,
    })


def text_or_blank(value):
    # turn a value into text, or empty text if it's missing
    if value is None:
        return ""
    return str(value)


def years_text(birth, death):
    # e.g. "1848 - 1927", or "1930 - " if there's no death year
    if birth is None:
        birth_text = "?"
    else:
        birth_text = str(birth)
    return birth_text + " - " + text_or_blank(death)


@app.route("/api/tree")
def tree_data():
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM people")
        people = cur.fetchall()
        cur.execute("SELECT * FROM families")
        families = cur.fetchall()
        cur.execute("SELECT * FROM family_children")
        links = cur.fetchall()

    # one entry per person, in the format family-chart expects
    tree = {}
    for p in people:
        tree[p["id"]] = {
            "id": p["id"],
            "data": {
                "first name": text_or_blank(p["forenames"]),
                "last name": text_or_blank(p["surname"]),
                "birthday": text_or_blank(p["birth"]),
                "years": years_text(p["birth"], p["death"]),
                "gender": text_or_blank(p["gender"]),   # only filled in for people added on the website
            },
            "rels": {"parents": [], "spouses": [], "children": []},
        }

    # group the children by family, e.g. kids["@F1@"] = ["@I123@", "@I456@"]
    kids = {}
    for link in links:
        family = link["family_id"]
        if family not in kids:
            kids[family] = []
        kids[family].append(link["child_id"])

    # fill in the relationships from each family
    for fam in families:
        dad = fam["father_id"]
        mum = fam["mother_id"]

        # the spreadsheet has no gender column, so we use the family role
        if dad:
            tree[dad]["data"]["gender"] = "M"
        if mum:
            tree[mum]["data"]["gender"] = "F"

        if dad and mum:
            tree[dad]["rels"]["spouses"].append(mum)
            tree[mum]["rels"]["spouses"].append(dad)

        for child in kids.get(fam["id"], []):
            for parent in (dad, mum):
                if parent:
                    tree[child]["rels"]["parents"].append(parent)
                    tree[parent]["rels"]["children"].append(child)

    return jsonify(list(tree.values()))


# ============================================================
# Adding a new relative
# ============================================================

# what each choice on the form means: (type of relative, their gender)
RELATIONS = {
    "father": ("parent", "M"),
    "mother": ("parent", "F"),
    "husband": ("partner", "M"),
    "wife": ("partner", "F"),
    "son": ("child", "M"),
    "daughter": ("child", "F"),
}


def year_or_none(text):
    # "1901" -> 1901, "" -> None, anything else -> "bad"
    text = text.strip()
    if text == "":
        return None
    if not text.isdigit():
        return "bad"
    return int(text)


def make_new_id(cur, table, start):
    # new IDs look like @NEW1@, @NEW2@ ... (people) or @FNEW1@ ... (families),
    # so they can't clash with the IDs from the spreadsheet.
    # try 1, 2, 3 ... until we find one that isn't used yet
    number = 1
    while True:
        new_id = start + str(number) + "@"
        cur.execute("SELECT id FROM " + table + " WHERE id = %s", (new_id,))
        if cur.fetchone() is None:
            return new_id
        number += 1


def get_gender(cur, person_id):
    # use the gender column if it's set, otherwise work it out from their family role
    cur.execute("SELECT gender FROM people WHERE id = %s", (person_id,))
    gender = cur.fetchone()["gender"]
    if gender:
        return gender
    cur.execute("SELECT id FROM families WHERE father_id = %s", (person_id,))
    if cur.fetchone():
        return "M"
    cur.execute("SELECT id FROM families WHERE mother_id = %s", (person_id,))
    if cur.fetchone():
        return "F"
    return None


def create_family(cur, parent_id, parent_gender):
    # a new family with just one parent filled in, returns the new family's ID
    family_id = make_new_id(cur, "families", "@FNEW")
    if parent_gender == "M":
        cur.execute("INSERT INTO families (id, father_id) VALUES (%s, %s)", (family_id, parent_id))
    else:
        cur.execute("INSERT INTO families (id, mother_id) VALUES (%s, %s)", (family_id, parent_id))
    return family_id


def fill_parent(cur, family_id, parent_id, parent_gender):
    # put someone into the empty father or mother slot of a family
    if parent_gender == "M":
        cur.execute("UPDATE families SET father_id = %s WHERE id = %s", (parent_id, family_id))
    else:
        cur.execute("UPDATE families SET mother_id = %s WHERE id = %s", (parent_id, family_id))


def find_family_without_partner(cur, person_id):
    # a family where this person is a parent but the other parent isn't known
    cur.execute("""
        SELECT id FROM families
        WHERE (father_id = %s AND mother_id IS NULL)
           OR (mother_id = %s AND father_id IS NULL)
    """, (person_id, person_id))
    return cur.fetchone()


def full_name(cur, person_id):
    cur.execute("SELECT forenames, surname FROM people WHERE id = %s", (person_id,))
    person = cur.fetchone()
    return (text_or_blank(person["forenames"]) + " " + text_or_blank(person["surname"])).strip()


def log_change(cur, person_id, description):
    # every add or remove also saves a line to the changes table,
    # the time is filled in by the database (see create_tables.py)
    cur.execute("INSERT INTO changes (person_id, description) VALUES (%s, %s)", (person_id, description))


@app.route("/person/<person_id>/add", methods=["POST"])
def add_relative(person_id):
    form = request.get_json()
    relation = form.get("relation", "")
    forenames = form.get("forenames", "").strip()
    surname = form.get("surname", "").strip()
    birth = year_or_none(form.get("birth", ""))
    death = year_or_none(form.get("death", ""))
    partner_id = form.get("partner", "")   # only used for a son or daughter
    # True when the user clicked an "ADD" box, which means
    # "this is the missing other parent of their children"
    missing_parent = form.get("missing_parent", False)

    # check the form first
    if relation not in RELATIONS:
        return jsonify({"error": "Please pick how they are related"}), 400
    if forenames == "":
        return jsonify({"error": "Please enter their first name"}), 400
    if birth == "bad" or death == "bad":
        return jsonify({"error": "Years must be numbers, e.g. 1901"}), 400

    kind, gender = RELATIONS[relation]

    with get_connection() as conn:
        cur = conn.cursor()

        cur.execute("SELECT id FROM people WHERE id = %s", (person_id,))
        if cur.fetchone() is None:
            return jsonify({"error": "Person not found"}), 404

        # work out where the new person goes BEFORE adding anything,
        # so nothing gets saved if there's a problem
        if kind == "parent":
            # the family they were born into (same query as in person() above)
            cur.execute("""
                SELECT f.id, f.father_id, f.mother_id
                FROM family_children fc
                JOIN families f ON f.id = fc.family_id
                WHERE fc.child_id = %s
            """, (person_id,))
            birth_family = cur.fetchone()
            if birth_family:
                if gender == "M" and birth_family["father_id"]:
                    return jsonify({"error": "They already have a father recorded"}), 400
                if gender == "F" and birth_family["mother_id"]:
                    return jsonify({"error": "They already have a mother recorded"}), 400

        elif kind == "partner":
            my_gender = get_gender(cur, person_id)
            if my_gender == gender:
                # the database stores each couple as a father and a mother
                return jsonify({"error": "A partner must be the opposite gender in this version"}), 400
            open_family = None
            if missing_parent:
                open_family = find_family_without_partner(cur, person_id)

        else:  # child
            my_gender = get_gender(cur, person_id)
            if partner_id:
                # the family this person has with the partner picked on the form
                cur.execute("""
                    SELECT id FROM families
                    WHERE (father_id = %s AND mother_id = %s) OR (father_id = %s AND mother_id = %s)
                """, (person_id, partner_id, partner_id, person_id))
                child_family = cur.fetchone()
                if child_family is None:
                    return jsonify({"error": "Those two people aren't partners"}), 400
            else:
                child_family = find_family_without_partner(cur, person_id)
                if child_family is None and my_gender is None:
                    return jsonify({"error": "Please add a partner for this person first, "
                                             "so we know if they are the father or mother"}), 400

        # now save the new person
        new_id = make_new_id(cur, "people", "@NEW")
        cur.execute(
            "INSERT INTO people (id, forenames, surname, birth, death, gender) VALUES (%s, %s, %s, %s, %s, %s)",
            (new_id, forenames, surname, birth, death, gender),
        )

        # and link them to the family
        if kind == "parent":
            if birth_family:
                fill_parent(cur, birth_family["id"], new_id, gender)
            else:
                family_id = create_family(cur, new_id, gender)
                cur.execute("INSERT INTO family_children VALUES (%s, %s)", (family_id, person_id))

        elif kind == "partner":
            if open_family:
                # fill in the missing parent of the family they already have
                fill_parent(cur, open_family["id"], new_id, gender)
            else:
                family_id = create_family(cur, person_id, "F" if gender == "M" else "M")
                fill_parent(cur, family_id, new_id, gender)

        else:  # child
            if child_family:
                family_id = child_family["id"]
            else:
                family_id = create_family(cur, person_id, my_gender)
            cur.execute("INSERT INTO family_children VALUES (%s, %s)", (family_id, new_id))

        # save a line in the changelog
        new_name = (forenames + " " + surname).strip()
        log_change(cur, new_id, "Added " + new_name + " as the " + relation + " of " + full_name(cur, person_id))

    return jsonify({"id": new_id})


# ============================================================
# Removing a person (only people added on the website)
# ============================================================

def tidy_family(cur, family_id):
    # after someone is removed, delete their family if it's now pointless:
    # no parents left, or one parent with no children
    cur.execute("SELECT father_id, mother_id FROM families WHERE id = %s", (family_id,))
    family = cur.fetchone()
    parents = 0
    if family["father_id"]:
        parents += 1
    if family["mother_id"]:
        parents += 1

    cur.execute("SELECT COUNT(*) AS total FROM family_children WHERE family_id = %s", (family_id,))
    children = cur.fetchone()["total"]

    if parents == 0 or (parents == 1 and children == 0):
        cur.execute("DELETE FROM family_children WHERE family_id = %s", (family_id,))
        cur.execute("DELETE FROM families WHERE id = %s", (family_id,))


@app.route("/person/<person_id>", methods=["DELETE"])
def remove_person(person_id):
    # only people added on the website can be removed, so the original data stays safe
    if not person_id.startswith("@NEW"):
        return jsonify({"error": "Only people added on the website can be removed"}), 400

    with get_connection() as conn:
        cur = conn.cursor()

        cur.execute("SELECT id FROM people WHERE id = %s", (person_id,))
        if cur.fetchone() is None:
            return jsonify({"error": "Person not found"}), 404

        # get their name now, before they're deleted, for the changelog
        name = full_name(cur, person_id)

        # every family they are in, as a parent or a child
        cur.execute("SELECT id FROM families WHERE father_id = %s OR mother_id = %s", (person_id, person_id))
        family_ids = [row["id"] for row in cur.fetchall()]
        cur.execute("SELECT family_id FROM family_children WHERE child_id = %s", (person_id,))
        family_ids += [row["family_id"] for row in cur.fetchall()]

        # take them out of those families, then delete them
        cur.execute("UPDATE families SET father_id = NULL WHERE father_id = %s", (person_id,))
        cur.execute("UPDATE families SET mother_id = NULL WHERE mother_id = %s", (person_id,))
        cur.execute("DELETE FROM family_children WHERE child_id = %s", (person_id,))
        cur.execute("DELETE FROM people WHERE id = %s", (person_id,))

        for family_id in family_ids:
            tidy_family(cur, family_id)

        log_change(cur, person_id, "Removed " + name)

    return jsonify({"removed": person_id})


# ============================================================
# Changelog
# ============================================================

@app.route("/changelog")
def changelog():
    with get_connection() as conn:
        # newest first. the LEFT JOIN tells us if the person is still in the tree,
        # so the page only links to people who haven't been removed
        changes = conn.execute("""
            SELECT c.changed_at, c.description, c.person_id, p.id AS still_there
            FROM changes c
            LEFT JOIN people p ON p.id = c.person_id
            ORDER BY c.id DESC
        """).fetchall()
    return render_template("changelog.html", changes=changes)


if __name__ == "__main__":
    app.run(debug=True)