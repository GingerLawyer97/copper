"""Drive the real UI end to end against the offline fakes."""

import asyncio

from copper import content, models, process, setup
from copper.tui.app import CopperApp
from copper.tui.browse import Browse
from copper.tui.wizard import Wizard


async def until(pilot, check, timeout=30, detail=None):
    for _ in range(int(timeout / 0.1)):
        if check():
            return
        await pilot.pause(0.1)
    extra = f": {detail()}" if detail else ""
    raise AssertionError(f"timed out after {timeout}s{extra}")


async def test_create_add_run_stop():
    app = CopperApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("n")
        await until(pilot, lambda: isinstance(app.screen, Wizard))
        wizard = app.screen
        await pilot.press("enter")
        await until(pilot, lambda: wizard.version == "26.4")
        await pilot.press("down", "enter")
        wizard.query_one("#name").value = "Test World"
        wizard.query_one("#port").value = "25881"
        await pilot.click("#next")
        assert "EULA" in str(wizard.query_one("#problem").content)
        wizard.query_one("#eula").value = True
        # Textual ignores clicks on a Button while its 0.2s "-active" flash is set.
        await until(pilot, lambda: not wizard.query_one("#next").has_class("-active"))
        await pilot.click("#next")
        def wizard_state():
            if isinstance(app.screen, Wizard):
                problem = str(app.screen.query_one("#problem").content)
                return f"screen=Wizard page={app.screen.page} busy={app.screen.busy} problem={problem!r}"
            return f"screen={type(app.screen).__name__} server={app.server}"

        await until(pilot, lambda: app.server is not None, detail=wizard_state)
        assert (app.server.name, app.server.mc_version) == ("Test World", "26.3")

        await pilot.press("a")
        await until(pilot, lambda: isinstance(app.screen, Browse) and app.screen.hits)
        await pilot.press("enter", "enter")
        await until(pilot, lambda: app.server.content)
        await pilot.press("escape")
        await until(pilot, lambda: app.query_one("#items").row_count == 1)

        await pilot.press("s")
        await until(pilot, lambda: app.status.state == "running")
        await pilot.press("slash", *"list", "enter")
        await until(pilot, lambda: "0 of a max" in app.server.log_file.read_text())
        server = app.server
    # Closing the UI leaves the server running
    assert (await process.status(server)).state == "running"

    app = CopperApp()
    async with app.run_test(size=(80, 24)) as pilot:
        await until(pilot, lambda: app.status.state == "running")
        await pilot.press("s")
        await until(pilot, lambda: app.status.state == "stopped")


async def test_settings_and_switching_servers():
    a = await setup.create("Alpha", "paper", "26.3", accept_eula=True)
    b = await setup.create("Beta [x]", "vanilla", "26.3", accept_eula=True)
    assert a.port != b.port
    app = CopperApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("7")
        app.fields["max-players"].value = "lots"
        app.save_settings()
        assert models.find("alpha").properties.get("max-players") == ""
        app.fields["max-players"].value = "5"
        app.fields["white-list"].value = True
        app.save_settings()
        props = models.find("alpha").properties
        assert (props.get("max-players"), props.get("white-list")) == ("5", "true")
        assert props.get("hardcore") == ""  # untouched defaults aren't written
        app.query_one("#servers").focus()  # the invalid value had moved focus to its field
        await pilot.press("down")
        await until(pilot, lambda: app.server.name == "Beta [x]")
        await pilot.press("4")
        assert app.query_one("#tabs").active == "content"
        assert content.scan(app.server) == []


async def test_other_themes_work():
    await setup.create("Alpha", "paper", "26.3", accept_eula=True)
    app = CopperApp()
    async with app.run_test() as pilot:
        for theme in ("copper-light", "nord", "textual-light"):
            app.theme = theme
            await pilot.pause()
    await asyncio.sleep(0)
