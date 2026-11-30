"""Arabic marks: each vowel mark on letters of each shape, for each master."""

SIZE, CELL = 64, 2
MARKS = [('Fatha', 'َ'), ('Damma', 'ُ'), ('Kasra', 'ِ'), ('Sukun', 'ْ'), ('Shadda', 'ّ'),
         ('Fathatan', 'ً'), ('Dammatan', 'ٌ'), ('Kasratan', 'ٍ'), ('Shadda a', 'َّ'),
         ('Shadda i', 'ِّ')]
BASES = 'ابحسصطعفكلمه'      # a stroke, a tooth, bowls, loops, an ascender and descenders


def draw(sheet, job):
    font = job.type
    marks = [(name, mark) for name, mark in MARKS if font.covers(mark)]
    bases = [base for base in BASES if font.covers(base)]
    if not marks or not bases:
        return 'the font has no Arabic marks yet'
    across = max(1, sheet.cols // CELL)
    down = max(1, (sheet.rows - 2) // CELL)
    inset = sheet.grid['unit'] / sheet.grid['module']
    for weight in sorted({font.low, font.high}):
        for column in range(0, len(marks), across):
            for row in range(0, len(bases), down):
                page_bases = bases[row:row + down]
                sheet.page()
                sheet.header(job.family, 'Arabic marks', f'Wght {weight:g}', sheet.size(SIZE), job.stamp)
                for place, (name, mark) in enumerate(marks[column:column + across]):
                    left = place * CELL + inset
                    sheet.label(name, left, 1, drop=0)
                    for line, base in enumerate(page_bases):
                        # Align by shaped ink: some Arabic bases overhang their origin.
                        sheet.text(base + mark, left, 2.5 + line * CELL, SIZE, weight, optical=True)
                for line in range(len(page_bases) + 1):
                    sheet.rule(2 + line * CELL)
