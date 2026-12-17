"""The only place where millimetres become PDF points and the y axis is flipped."""
MM_PER_INCH = 25.4
PT_PER_MM = 72 / MM_PER_INCH


def pt(mm):
    return mm * PT_PER_MM


def mm(points):
    return points / PT_PER_MM


class PageSpace:
    """Top-left millimetres on a page or spread canvas -> PDF points on one physical page.

    `page_index` 1 is the right-hand page of a spread: the same canvas, shifted by one trim width.
    """

    def __init__(self, trim_w, trim_h, bleed, page_index=0):
        self.trim_w, self.trim_h, self.bleed = trim_w, trim_h, bleed
        self.offset = trim_w * page_index
        self.width, self.height = pt(trim_w + 2 * bleed), pt(trim_h + 2 * bleed)

    def x(self, x_mm):
        return pt(x_mm - self.offset + self.bleed)

    def y(self, y_mm):
        return self.height - pt(y_mm + self.bleed)

    def rect(self, frame):
        """(left, bottom, width, height) in points."""
        return self.x(frame.x), self.y(frame.bottom), pt(frame.w), pt(frame.h)

    @property
    def trim_box(self):
        b = pt(self.bleed)
        return b, b, self.width - b, self.height - b

    @property
    def bleed_box(self):
        return 0, 0, self.width, self.height
