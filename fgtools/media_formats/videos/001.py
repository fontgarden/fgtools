"""001. A two-poster loop: the family signature and its initials on a moving press bed."""

def ease(value):
    value = min(1, max(0, value))
    return value ** 3 * (value * (value * 6 - 15) + 10)


def draw(sheet, job):
    font = job.type
    names = job.family.split()
    if not names or not all(font.covers(name) for name in names):
        names = [word for words in job.words.values() for word in words
                 if font.covers(word) and not font.avoid.intersection(word)][:2] or list(job.glyphs[:1])
    if not names:
        return 'the font has no display letters'

    weight = max(font.low, min(650, font.high))
    lines = [names[0], ' '.join(names[1:])] if len(names) > 1 else names
    live_height = sheet.y(sheet.rows) - sheet.y(0)
    for size in (512, 256, 128, 64, 32):
        measures = [font.measure(line, weight, size=size) for line in lines]
        widths = [(right - left) * size for _, left, right in measures]
        if max(widths) <= sheet.measure and len(lines) * size <= live_height:
            break
    else:
        return 'the family signature exceeds the safe area'

    width, height = sheet.grid['width'], sheet.grid['height']
    center_x, center_y = sheet.x(sheet.cols / 2), sheet.y(sheet.rows / 2)
    axes = font.axes(weight, size)
    leading = round(size * (font.cap + .12) / 16) * 16
    paths = []
    for index, (line, measure, line_width) in enumerate(zip(lines, measures, widths)):
        # The second line lands flush right under the first. The lockup stays
        # together on a wide screen and sits inside the Reel controls on a phone.
        left = center_x - max(widths) / 2
        if index:
            left += max(widths) - line_width
        top = center_y + (index - (len(lines) - 1) / 2) * leading - size * font.cap / 2
        x, baseline = left - measure[1] * size, top + size * font.cap
        paths.append(font.text_path(line, x, baseline, size, axes, ()))

    initials = ''.join(word[0] for word in names)
    for display_size in range(1024, 31, -8):
        initials_path = font.text_path(initials, 0, 0, display_size, font.axes(weight, display_size), ())
        xs = [x for cmd in initials_path for x in cmd[1::2]]
        ys = [y for cmd in initials_path for y in cmd[2::2]]
        if xs and max(xs)-min(xs) <= sheet.measure and max(ys)-min(ys) <= live_height:
            break
    else:
        return 'the initials exceed the safe area'
    ix = center_x - (min(xs) + max(xs))/2
    iy = center_y - (min(ys) + max(ys))/2
    def shift(path, dx, dy):
        return [(op, *(v + (dy if i % 2 else dx) for i,v in enumerate(coords))) for op,*coords in path]

    for frame in range(128):
        page, tick = divmod(frame, 64)
        position = page + ease((tick - 32) / 31)
        sheet.page(1 / 30)
        for plate in (page, page + 1):
            dy = height * (plate - position)
            if abs(dy) >= height:
                continue
            if plate % 2:
                sheet.rect(0, dy, width, height, 'accent')
                sheet.path(shift(initials_path, ix, iy + dy), 'ground')
            else:
                sheet.rect(0, dy, width, height, 'ground')
                for path in paths:
                    sheet.path(shift(path, 0, dy), 'ink')
