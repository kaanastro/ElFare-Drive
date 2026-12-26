import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';

const appId = 'local.elfare.GestureMouse';

function present() {
    const window = global.get_window_actors().map(a => a.meta_window)
        .find(w => w?.get_gtk_application_id() === appId);
    if (window) {
        Main.activateWindow(window);
    } else {
        const app = Gio.DesktopAppInfo.new(appId + '.desktop');
        app?.launch([], global.create_app_launch_context(global.get_current_time(), -1));
    }
    return Clutter.EVENT_STOP;
}

export default class ElFare extends Extension {
    enable() {
        this.button = new PanelMenu.Button(0, 'ElFare', true);
        this.button.add_child(new St.Icon({
            gicon: new Gio.FileIcon({file: this.dir.get_child('elfare.svg')}),
            style_class: 'system-status-icon',
            icon_size: 18,
        }));
        this.button.connect('button-press-event', (_actor, event) =>
            event.get_button() === 1 ? present() : Clutter.EVENT_PROPAGATE);
        this.button.connect('key-press-event', (_actor, event) =>
            [Clutter.KEY_Return, Clutter.KEY_space].includes(event.get_key_symbol())
                ? present() : Clutter.EVENT_PROPAGATE);
        Main.panel.addToStatusArea(this.uuid, this.button, 0, 'right');
    }

    disable() {
        this.button?.destroy();
        this.button = null;
    }
}
