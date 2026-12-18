"""Desktop for the standalone virtual CPU."""
import re
from collections import deque
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GtkSource", "5")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gtk, GtkSource, Pango

from fx5sim import CPU, SCAN_MS, LocalLink, Profile, Program


SHARE = Path("/usr/share/fx5u-sim")
EXAMPLES = SHARE / "examples"
_GROUPS = {"X": "입력", "Y": "출력", "M": "내부 릴레이", "L": "래치", "B": "링크 릴레이", "D": "데이터", "W": "링크 레지스터", "R": "파일", "SM": "특수 릴레이", "SD": "특수 레지스터"}
for _prefix, _name in (("T", "타이머"), ("ST", "적산 타이머"), ("C", "카운터")):
    for _suffix, _part in (("C", "코일"), ("S", "접점"), ("N", "현재값")):
        _GROUPS[_prefix + _suffix] = f"{_name} {_part}"


def _label(text, style):
    return Gtk.Label(label=text, xalign=0, css_classes=[style])


def _box(style, gap):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=[style], spacing=gap)


def _button(title, icon, callback):
    button = Gtk.Button()
    content = Gtk.Box(spacing=7, halign=Gtk.Align.CENTER)
    content.append(Gtk.Image.new_from_icon_name(icon))
    content.append(Gtk.Label(label=title))
    button.set_child(content)
    button.connect("clicked", callback)
    return button


def _grow(widget):
    widget.set_hexpand(True)
    return widget


def _color(hexcode):
    color = Gdk.RGBA()
    if not color.parse(hexcode):
        raise ValueError(hexcode)
    return color


class _Trace(Gtk.Widget):
    line = _color("#118774")
    grid = _color("#dce6ef")
    fill = _color("#d6f2eb")
    cursor = _color("#6d89a6")

    def __init__(self):
        super().__init__(hexpand=True, vexpand=True, height_request=19)
        self.samples = deque(maxlen=200)

    def do_snapshot(self, snapshot):
        width, height = self.get_width(), self.get_height()

        def bar(x, y, w, h, color):
            rect = Graphene.Rect()
            rect.init(x, y, w, h)
            snapshot.append_color(color, rect)

        for col in range(11):
            bar(round((width - 1) * col / 10), 1, 1, height - 2, self.grid)
        bottom = height - 5
        bar(0, bottom, width, 1, self.grid)
        if not self.samples:
            return
        dx = (width - 1) / max(10, ((len(self.samples) + 9) // 10) * 10)
        prev = self.samples[0]
        for index, value in enumerate(self.samples):
            x = round(index * dx)
            end = round((index + 1) * dx)
            if value:
                bar(x, 4, end - x, bottom - 2, self.fill)
            if value != prev:
                bar(x - 1, 3, 2, bottom - 1, self.line)
            bar(x, 3 if value else bottom, end - x, 2, self.line)
            prev = value
        bar(end, 1, 1, height - 2, self.cursor)


class _Signals(Gtk.Box):
    def __init__(self, items):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["card", "signals"], vexpand=False, spacing=6)
        head = Gtk.Box(spacing=8)
        head.append(_grow(_label("비트 파형", "heading")))
        self.caption = _label("", "muted")
        head.append(self.caption)
        self.append(head)
        self.traces = {}
        for item in items:
            row = Gtk.Box(spacing=10)
            name = _label(str(item), "address")
            name.set_width_chars(8)
            row.append(name)
            self.traces[item] = _Trace()
            row.append(self.traces[item])
            self.append(row)

    def sample(self, cpu):
        for item, trace in self.traces.items():
            trace.samples.append(cpu.read(item))

    def refresh(self, cpu):
        self.caption.set_text(f"최근 {min(200, cpu.scans)}스캔   ·   1스캔 {SCAN_MS} ms")
        for trace in self.traces.values():
            trace.queue_draw()


class _Position(Gtk.Box):
    def __init__(self, cpu):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["card", "signals"], spacing=10)
        self.numbers = sorted(cpu.program.axes)
        top = Gtk.Box(spacing=10)
        top.append(_label("가상 축", "heading"))
        self.selector = Gtk.DropDown.new_from_strings([f"{n}축" for n in self.numbers])
        self.selector.set_visible(len(self.numbers) > 1)
        top.append(self.selector)
        self.phase = _grow(_label("", "phase"))
        top.append(self.phase)
        path = cpu.profile.path
        file_label = _label("축 설정 필요" if path is None else Path(path).name, "muted")
        file_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        file_label.set_max_width_chars(24)
        top.append(file_label)
        self.append(top)
        data = Gtk.Box(homogeneous=True, spacing=15)
        self.values = []
        for name in ("현재 위치  ·  pulse", "목표 위치  ·  pulse", "현재 속도  ·  pps"):
            cell = _box("metric", 3)
            cell.append(_label(name, "muted"))
            value = _label("", "number")
            cell.append(value)
            self.values.append(value)
            data.append(cell)
        self.append(data)
        self.bar = Gtk.ProgressBar()
        self.append(self.bar)
        self.info = _label("", "muted")
        self.append(self.info)

    def refresh(self, cpu):
        number = self.numbers[self.selector.get_selected()]
        axis = cpu.axes[number]
        settings = axis.settings
        self.phase.set_text(f"{number}축  ·  {axis.state}")
        self.phase.set_css_classes(["phase", "aborted" if axis.stopping else "normal"])
        for label, value in zip(self.values, (axis.position, axis.target, round(axis.speed)), strict=True):
            label.set_text(f"{value:,}")
        delta = axis.target - axis.origin
        progress = (axis.position - axis.origin) / delta if delta else int(axis.state == "완료")
        self.bar.set_fraction(max(0, min(progress, 1)))
        mode = ("미사용", "PULSE/SIGN", "CW/CCW")[settings.mode]
        self.info.set_text(f"{mode}    최고 {settings.maximum:,}  ·  바이어스 {settings.bias:,} pps    가속 {settings.acceleration}  ·  감속 {settings.deceleration} ms")
        if axis.limit != axis.requested:
            self.phase.set_text(f"{number}축  ·  {axis.state}  ·  지령 {axis.requested:,} → {axis.limit:,} pps")

def _device_row():
    row = Gtk.Box(spacing=10, css_classes=["device-row"])
    row.name = _label("주소", "address")
    row.name.set_size_request(74, -1)
    row.kind = _grow(_label("용도", "muted"))
    row.kind.set_ellipsize(Pango.EllipsizeMode.END)
    row.kind.set_width_chars(7)
    row.value = _label("현재값", "value")
    row.value.set_size_request(72, -1)
    row.value.set_xalign(1)
    row.control = Gtk.Box(valign=Gtk.Align.CENTER, width_request=76)
    for cell in (row.name, row.kind, row.value, row.control):
        row.append(cell)
    return row


class _Devices(Gtk.Box):
    def __init__(self, panel):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["card", "devices"], width_request=416, hexpand=False)
        self.panel = panel
        self.cpu = panel.cpu
        self.rows = set()
        top = Gtk.Box(spacing=8, css_classes=["device-top"])
        top.append(_label("가상 디바이스", "heading"))
        self.count = _grow(_label("", "muted"))
        top.append(self.count)
        copy = _button("주소 복사", "edit-copy-symbolic", self.copy_addresses)
        copy.add_css_class("flat")
        copy.set_tooltip_text("GX Monitor의 모니터 주소 칸에 붙여넣을 목록입니다.")
        top.append(copy)
        self.append(top)
        head = _device_row()
        head.add_css_class("columns")
        head.control.append(Gtk.Label(label="값 변경", css_classes=["muted"], hexpand=True))
        self.append(head)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self.setup)
        factory.connect("bind", self.bind)
        factory.connect("unbind", self.unbind)
        self.listing = Gtk.ListView(factory=factory, show_separators=True)
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(self.listing)
        self.append(scroll)
        self.help = _label("", "advice")
        self.help.set_wrap(True)
        self.help.set_max_width_chars(36)
        self.append(self.help)

    def load(self):
        self.listing.set_model(None)
        self.items = sorted(self.cpu.program.used, key=lambda d: (tuple(_GROUPS).index(d.kind), d.value))
        self.names = {address: name for name, address in self.cpu.program.labels.items() if address}
        self.count.set_text(f"{len(self.items)}점")
        model = Gtk.StringList.new([str(item) for item in self.items])
        self.listing.set_model(Gtk.NoSelection(model=model))

    def copy_addresses(self, button):
        addresses = [str(item) for item in self.items]
        for number in sorted(self.cpu.program.axes):
            for offset in range(6):
                address = f"SD{5500 + (number - 1) * 40 + offset}"
                if address not in addresses:
                    addresses.append(address)
        if not 1 <= len(addresses) <= 64:
            self.panel.message("GX Monitor 주소 복사는 1~64점일 때 사용할 수 있습니다.", True)
            return
        button.get_clipboard().set(", ".join(addresses))
        self.panel.message("주소를 복사했습니다. GX Monitor의 모니터 주소 칸에 붙여넣으세요.", False)

    def setup(self, factory, cell):
        row = _device_row()
        row.switch = Gtk.Switch(valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        row.edit = Gtk.Button(label="변경", css_classes=["change"])
        row.locked = _label("읽기 전용", "locked")
        for child in (row.switch, row.edit, row.locked):
            child.set_halign(Gtk.Align.CENTER)
            child.set_hexpand(True)
            row.control.append(child)
        row.busy = False
        cell.set_child(row)

    def bind(self, factory, cell):
        row = cell.get_child()
        row.item = self.items[cell.get_position()]
        item = row.item
        name = str(item)
        row.name.set_text(name)
        purpose = self.names[name] if name in self.names else _GROUPS[item.kind]
        row.kind.set_text(purpose)
        row.kind.set_tooltip_text(purpose)
        row.switch.set_visible(item.kind in ("X", "Y", "M", "B", "L"))
        row.edit.set_visible(item.kind in ("D", "W", "R"))
        row.locked.set_visible(not row.edit.get_visible() and not row.switch.get_visible())
        row.switch.set_tooltip_text(f"{name} 가상 값 전환")
        row.edit.set_tooltip_text(f"{name} 값 변경")
        self.rows.add(row)
        self.refresh_row(row)
        row.on_switch = row.switch.connect("notify::active", self.toggle, row)
        row.on_edit = row.edit.connect("clicked", lambda _: self.panel.change(row.item))

    def unbind(self, factory, cell):
        row = cell.get_child()
        row.switch.disconnect(row.on_switch)
        row.edit.disconnect(row.on_edit)
        self.rows.remove(row)

    def toggle(self, switch, prop, row):
        if not row.busy:
            self.cpu.write(row.item, int(switch.get_active()))
            self.refresh_row(row)

    def refresh_row(self, row):
        value = self.cpu.read(row.item)
        if row.item.bit:
            row.busy = True
            row.switch.set_active(bool(value))
            row.busy = False
            row.value.set_text("ON" if value else "OFF")
            row.value.set_css_classes(["value", "on" if value else "off"])
        else:
            signed = value - 65536 if value >= 32768 else value
            row.value.set_text(str(value if row.item.kind == "CN" else signed))
            row.value.set_css_classes(["value"])
            row.value.set_tooltip_text(f"INT {signed}   ·   UINT {value}   ·   0x{value:04X}")

    def refresh(self):
        for row in self.rows:
            self.refresh_row(row)


class Simulator:
    def __init__(self, app):
        self.window = Gtk.ApplicationWindow(application=app, title="FX5U Simulator", default_width=1170, default_height=765)
        self.window.set_icon_name("fx5u-sim")
        css = Gtk.CssProvider()
        css.load_from_path(str(SHARE / "style.css"))
        Gtk.StyleContext.add_provider_for_display(self.window.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.cpu = CPU(Program(EXAMPLES / "Counter.st"), Profile(None))
        self.running = False
        self.timer = None
        self.detail = None
        self.window.add_css_class("sim")
        self.window.set_titlebar(self.titlebar())
        root = _box("root", 0)
        self.window.set_child(root)
        root.append(self.toolbar())
        body = Gtk.Box(spacing=15, vexpand=True, css_classes=["body"])
        root.append(body)
        self.left = _grow(_box("left", 14))
        body.append(self.left)
        self.devices = _Devices(self)
        body.append(self.devices)
        self.left.append(self.editor())
        self.info = _grow(_label("", "message"))
        self.info.set_ellipsize(Pango.EllipsizeMode.END)
        foot = Gtk.Box(spacing=10, css_classes=["foot"])
        foot.append(self.info)
        foot.append(_label("가상 CPU 전용  ·  실물 출력 없음", "muted"))
        root.append(foot)
        self.display()
        try:
            self.link = LocalLink(self.cpu)
        except OSError as error:
            self.host.set_text("SLMP 열기 실패")
            self.clients.set_text("연결 불가")
            root.set_sensitive(False)
            self.message(f"127.0.0.1 포트 15001을 열 수 없습니다. 중복 실행을 확인하세요. {error}", True)
            self.window.present()
            return
        self.window.connect("close-request", self.close)
        self.refresh_timer = GLib.timeout_add(80, self.refresh)
        self.refresh()
        self.window.present()

    def titlebar(self):
        handle = Gtk.WindowHandle()
        band = Gtk.Box(spacing=12, css_classes=["bar"])
        handle.set_child(band)
        icon = Gtk.Image.new_from_icon_name("fx5u-sim")
        icon.set_pixel_size(32)
        band.append(icon)
        band.append(_label("FX5U Simulator", "brand"))
        band.append(_grow(_label("MELSEC iQ-F", "series")))
        self.host = _label(f"SLMP    {LocalLink.endpoint[0]} : {LocalLink.endpoint[1]}", "host")
        self.host.set_selectable(True)
        band.append(self.host)
        self.clients = _label("연결 대기", "clients")
        band.append(self.clients)
        band.append(Gtk.WindowControls(side=Gtk.PackType.END))
        return handle

    def toolbar(self):
        row = Gtk.Box(spacing=8, css_classes=["toolbar"])
        row.append(_button("프로그램 열기", "document-open-symbolic", lambda _: self.choose(False)))
        row.append(_button("축 설정", "document-properties-symbolic", lambda _: self.choose(True)))
        examples = Gtk.MenuButton(label="예제")
        popover = Gtk.Popover()
        menu = _box("menu", 3)
        for filename, title in (("Counter", "카운터"), ("Move", "위치결정  ·  1축")):
            button = Gtk.Button(label=title, css_classes=["flat"])
            button.connect("clicked", self.example, filename, popover)
            menu.append(button)
        popover.set_child(menu)
        examples.set_popover(popover)
        row.append(examples)
        row.append(_grow(Gtk.Box()))
        self.state = _label("일시 정지", "status")
        row.append(self.state)
        self.run_button = _button("실행", "media-playback-start-symbolic", self.toggle_run)
        self.run_button.add_css_class("run")
        row.append(self.run_button)
        self.step_button = _button("1 스캔", "media-skip-forward-symbolic", self.single)
        row.append(self.step_button)
        reset = _button("초기화", "edit-undo-symbolic", self.reset)
        reset.set_tooltip_text("가상 CPU의 모든 입력·메모리·축 위치와 스캔 시간을 초기화합니다.")
        row.append(reset)
        return row

    def editor(self):
        card = _box("code", 0)
        card.set_vexpand(True)
        header = Gtk.Box(spacing=12, css_classes=["file-bar"])
        self.badge = _label("ST", "badge")
        header.append(self.badge)
        self.filename = _grow(_label("", "filename"))
        self.filename.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        header.append(self.filename)
        header.append(_label("읽기 전용", "readonly"))
        reload = _button("다시 읽기", "view-refresh-symbolic", self.reload)
        reload.add_css_class("flat")
        reload.set_tooltip_text("디스크에서 프로그램과 축 설정을 다시 읽고 가상 CPU를 초기화합니다.")
        header.append(reload)
        card.append(header)
        self.languages = GtkSource.LanguageManager()
        self.languages.prepend_search_path(str(SHARE))
        self.language = self.languages.get_language("st")
        schemes = GtkSource.StyleSchemeManager()
        schemes.prepend_search_path(str(SHARE))
        scheme = schemes.get_scheme("gx-dark")
        if self.language is None or scheme is None:
            raise RuntimeError("설치된 ST 언어와 색상 정의를 확인하세요.")
        self.buffer = GtkSource.Buffer()
        self.buffer.set_style_scheme(scheme)
        self.view = GtkSource.View(buffer=self.buffer, editable=False, cursor_visible=False, monospace=True, tab_width=4, show_line_numbers=True)
        self.view.set_left_margin(13)
        self.view.set_top_margin(13)
        self.view.set_bottom_margin(13)
        scroll = Gtk.ScrolledWindow(vexpand=True, min_content_height=140)
        scroll.set_child(self.view)
        card.append(scroll)
        metrics = Gtk.Box(spacing=10, css_classes=["metrics"])
        metrics.append(_label("누적 스캔", "readonly"))
        self.scans = _grow(_label("0", "reading"))
        metrics.append(self.scans)
        metrics.append(_label("가상 시간", "readonly"))
        self.elapsed = _grow(_label("0.000 s", "reading"))
        metrics.append(self.elapsed)
        metrics.append(_label(f"1스캔  {SCAN_MS} ms", "readonly"))
        card.append(metrics)
        return card

    def display(self):
        p = self.cpu.program
        self.filename.set_text(p.path.name)
        self.filename.set_tooltip_text(str(p.path))
        self.badge.set_text("IL" if p.binary else "ST")
        self.buffer.set_language(None if p.binary else self.language)
        self.buffer.set_text(p.source)
        self.view.scroll_to_iter(self.buffer.get_start_iter(), 0, True, 0, 0)
        self.devices.load()
        if self.detail is not None:
            self.left.remove(self.detail)
        bits = [item for item in self.devices.items if item.bit]
        self.detail = None
        if p.axes:
            self.detail = _Position(self.cpu)
        elif bits:
            self.detail = _Signals(bits[:5])
        if self.detail is not None:
            self.left.append(self.detail)
        if p.path == EXAMPLES / "Counter.st":
            self.devices.help.set_text("D101을 3으로 바꾸고 X10과 Y10을 켜세요.\n1 스캔을 세 번 누르면 M0과 M15가 켜집니다.\nX7을 켜면 증가가 멈춥니다.")
        elif p.path == EXAMPLES / "Move.st":
            self.devices.help.set_text("X0을 켜고 실행하세요.\n4,000펄스에 도달하면 M100이 켜집니다.\n도중에 X0을 끄면 감속 후 M101이 켜집니다.")
        else:
            self.devices.help.set_text("스위치와 변경 버튼으로 가상 값을 바꿀 수 있습니다. 프로그램이 쓰는 값은 다음 스캔에 다시 바뀔 수 있습니다.")
        self.ready()

    def ready(self):
        self.status()
        p = self.cpu.program
        disabled = [str(n) for n in sorted(p.axes) if not self.cpu.axes[n].settings.mode]
        if disabled:
            self.message(f"{', '.join(disabled)}축 미사용 · 축 설정에서 펄스 출력을 지정한 .gxparam을 여세요.", True)
        elif p.axes:
            self.message("이상적인 펄스 이동을 계산합니다. 서보 부하와 게인, 기계 안전은 검증할 수 없습니다.", False)
        else:
            self.message("GX Monitor에서 127.0.0.1과 TCP 포트 15001로 접속하세요. ST를 저장한 뒤 다시 읽기로 반영합니다.", False)
        self.values()

    def message(self, text, error):
        self.info.set_text(text)
        self.info.set_tooltip_text(text)
        self.info.set_css_classes(["message", "error" if error else "hint"])

    def replace(self, program_path, profile_path):
        self.pause()
        try:
            program = Program(program_path)
            profile = Profile(profile_path)
        except (OSError, ValueError) as error:
            self.message(f"열기 실패 · 이전 프로그램 유지 · {error}", True)
            return
        self.cpu.reset(program, profile)
        self.display()

    def example(self, button, name, popover):
        popover.popdown()
        self.replace(EXAMPLES / f"{name}.st", EXAMPLES / "Move.gxparam" if name == "Move" else None)

    def choose(self, axis):
        self.pause()
        group = Gtk.FileFilter()
        group.set_name("축 파라미터" if axis else "FX5U 프로그램")
        for ext in (("gxparam",) if axis else ("st", "xml", "gx3", "fx5code")):
            group.add_suffix(ext)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(group)
        dialog = Gtk.FileDialog(title="축 설정 열기" if axis else "프로그램 열기", filters=filters)
        dialog.open(self.window, None, self.selected, axis)

    def selected(self, dialog, result, axis):
        try:
            path = dialog.open_finish(result).get_path()
        except GLib.Error as error:
            if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                self.message(f"파일 선택 실패 · {error}", True)
            return
        if path is None:
            self.message("로컬 디스크의 파일을 선택하세요.", True)
            return
        if axis:
            self.replace(self.cpu.program.path, Path(path))
        else:
            self.replace(Path(path), None)

    def reload(self, button):
        self.replace(self.cpu.program.path, self.cpu.profile.path)

    def reset(self, button):
        self.pause()
        self.cpu.reset(self.cpu.program, self.cpu.profile)
        if isinstance(self.detail, _Signals):
            for trace in self.detail.traces.values():
                trace.samples.clear()
        self.ready()

    def change(self, item):
        self.pause()
        dialog = Gtk.Window(title=f"{item} 가상 값 변경", transient_for=self.window, modal=True, resizable=False, default_width=360)
        box = _box("edit", 12)
        dialog.set_child(box)
        previous = self.cpu.read(item)
        box.append(_label(f"{item}    ·    현재값  {previous}  /  0x{previous:04X}", "heading"))
        entry = Gtk.Entry(text=str(previous), activates_default=True)
        box.append(entry)
        help_text = _label("-32768 ~ 65535 범위의 정수를 입력하세요.", "muted")
        box.append(help_text)
        actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        cancel = Gtk.Button(label="취소")
        cancel.connect("clicked", lambda button: button.get_root().close())
        actions.append(cancel)
        apply = Gtk.Button(label="변경", css_classes=["suggested-action"])
        actions.append(apply)
        box.append(actions)
        dialog.set_default_widget(apply)

        def save(button):
            try:
                text = entry.get_text().strip()
                if not re.fullmatch(r"[+-]?[0-9]{1,5}", text):
                    raise ValueError("-32768 ~ 65535 범위의 정수를 입력하세요.")
                value = int(text, 10)
                with self.cpu.lock:
                    if self.cpu.read(item) != previous:
                        raise ValueError("값이 바뀌었습니다. 취소 후 다시 열어주세요.")
                    self.cpu.write(item, value)
            except ValueError as error:
                help_text.set_css_classes(["error"])
                help_text.set_text(str(error))
                return
            self.values()
            button.get_root().close()

        apply.connect("clicked", save)
        dialog.present()
        entry.grab_focus()
        entry.select_region(0, -1)

    def status(self):
        content = self.run_button.get_child()
        content.get_first_child().set_from_icon_name("media-playback-pause-symbolic" if self.running else "media-playback-start-symbolic")
        content.get_last_child().set_text("일시 정지" if self.running else "실행")
        self.run_button.set_css_classes(["run", "pause"] if self.running else ["run"])
        broken = bool(self.cpu.fault)
        self.state.set_text("오류" if broken else "실행 중" if self.running else "일시 정지")
        self.state.set_css_classes(["status", "error" if broken else "normal" if self.running else "paused"])
        self.run_button.set_sensitive(not broken)
        self.step_button.set_sensitive(not broken and not self.running)

    def pause(self):
        if self.running:
            GLib.source_remove(self.timer)
            self.timer = None
            self.running = False
            self.status()
            self.values()

    def toggle_run(self, button):
        if self.running:
            self.pause()
        else:
            self.running = True
            self.status()
            self.timer = GLib.timeout_add(SCAN_MS, self.scan)

    def scan(self):
        try:
            with self.cpu.lock:
                self.cpu.step()
                if isinstance(self.detail, _Signals):
                    self.detail.sample(self.cpu)
        except ValueError as error:
            self.timer = None
            self.running = False
            self.status()
            self.message(f"정지 · {error}" + (" · 초기화가 필요합니다." if self.cpu.fault else ""), True)
            self.values()
            return False
        return self.running

    def single(self, button):
        self.scan()
        self.values()

    def values(self):
        with self.cpu.lock:
            self.scans.set_text(f"{self.cpu.scans:,}")
            self.elapsed.set_text(f"{self.cpu.scans * SCAN_MS / 1000:,.3f} s")
            self.devices.refresh()
            if self.detail is not None:
                self.detail.refresh(self.cpu)

    def refresh(self):
        with self.cpu.lock:
            count = len(self.link.clients)
        self.clients.set_text(f"{count}대 연결" if count else "연결 대기")
        self.clients.set_css_classes(["clients", "connected"] if count else ["clients"])
        self.values()
        return True

    def close(self, window):
        self.pause()
        GLib.source_remove(self.refresh_timer)
        self.devices.listing.set_model(None)
        self.link.close()
        return False
