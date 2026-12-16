from ableton.v2.control_surface import ControlSurface
from _Framework.EncoderElement import EncoderElement
import Live

from . import abletonosc

import importlib
import traceback
import logging
import os
import tempfile

logger = logging.getLogger("abletonosc")

class Manager(ControlSurface):
    def __init__(self, c_instance):
        ControlSurface.__init__(self, c_instance)

        self.log_level = "info"

        self.handlers = []
        self.midi_mappings = {}
        # hypnomix patch: these exist whatever happens below, so disconnect() never trips over a half-built script
        self.osc_server = None
        self.log_file_handler = None
        self.live_osc_error_handler = None
        self._stopped = False

        try:
            self.osc_server = abletonosc.OSCServer()
        except OSError as msg:
            self.show_message("AbletonOSC: Couldn't bind to port %d (%s)" % (abletonosc.OSC_LISTEN_PORT, msg))
            logger.info("Couldn't bind to port %d (%s)" % (abletonosc.OSC_LISTEN_PORT, msg))
            return

        self.schedule_message(0, self.tick)
        # hypnomix patch: a log file that cannot be opened (a read-only folder, a full disk) is not a port that
        # is taken: the script goes on without the file instead of answering nothing at all
        try:
            self.start_logging()
        except Exception as msg:
            logger.warning("AbletonOSC: no log file (%s)" % msg)
        self.init_api()

        self.show_message("AbletonOSC: Listening for OSC on port %d" % abletonosc.OSC_LISTEN_PORT)
        logger.info("Started AbletonOSC on address %s" % str(self.osc_server._local_addr))


    def start_logging(self):
        """
        Start logging to a local logfile (logs/abletonosc.log),
        and relay error messages via OSC.
        """
        module_path = os.path.dirname(os.path.realpath(__file__))
        self.log_file_handler = None
        # hypnomix patch: beside the script as before, or in the temporary folder when that place cannot be
        # written. The file is UTF-8 (a track name is logged as it is) and is kept to a few megabytes: at
        # "info" every request writes a line, and a scan makes thousands.
        for log_dir in (os.path.join(module_path, "logs"), os.path.join(tempfile.gettempdir(), "abletonosc-logs")):
            try:
                os.makedirs(log_dir, 0o755, exist_ok=True)
                log_path = os.path.join(log_dir, "abletonosc.log")
                try:
                    from logging.handlers import RotatingFileHandler
                    self.log_file_handler = RotatingFileHandler(log_path, maxBytes=2 * 1024 * 1024, backupCount=1,
                                                                encoding="utf-8")
                except ImportError:
                    self.log_file_handler = logging.FileHandler(log_path, encoding="utf-8")
                break
            except OSError:
                continue
        if self.log_file_handler is not None:
            self.log_file_handler.setLevel(self.log_level.upper())
            formatter = logging.Formatter('(%(asctime)s) [%(levelname)s] %(message)s')
            self.log_file_handler.setFormatter(formatter)
            logger.addHandler(self.log_file_handler)

        class LiveOSCErrorLogHandler(logging.StreamHandler):
            def emit(handler, record):
                try:
                    message = record.getMessage()
                    # hypnomix patch: a message without a colon is sent whole (it used to raise here)
                    head, colon, rest = message.partition(":")
                    message = rest.lstrip() if colon else message
                    self.osc_server.send("/live/error", (message,))
                except Exception:
                    # If the connection is dead, silently ignore errors as there's not much more we can do
                    pass
        self.live_osc_error_handler = LiveOSCErrorLogHandler()
        self.live_osc_error_handler.setLevel(logging.ERROR)
        logger.addHandler(self.live_osc_error_handler)

    def stop_logging(self):
        # hypnomix patch: only what was set up is taken down, and the log file is closed (left open, Windows
        # keeps it locked and the next update of the script's folder fails)
        for name in ("log_file_handler", "live_osc_error_handler"):
            handler = getattr(self, name, None)
            if handler is None:
                continue
            logger.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass
            setattr(self, name, None)

    def init_api(self):
        def test_callback(params):
            self.show_message("Received OSC OK")
            self.osc_server.send("/live/test", ("ok",))
        def reload_callback(params):
            self.reload_imports()
        def get_log_level_callback(params):
            return (self.log_level,)
        def set_log_level_callback(params):
            log_level = params[0]
            assert log_level in ("debug", "info", "warning", "error", "critical")
            self.log_level = log_level
            if self.log_file_handler is not None:
                self.log_file_handler.setLevel(self.log_level.upper())
        def show_message_callback(params):
            self.show_message(params[0])

        self.osc_server.add_handler("/live/test", test_callback)
        self.osc_server.add_handler("/live/api/reload", reload_callback)
        self.osc_server.add_handler("/live/api/get/log_level", get_log_level_callback)
        self.osc_server.add_handler("/live/api/set/log_level", set_log_level_callback)
        self.osc_server.add_handler("/live/api/show_message", show_message_callback)

        with self.component_guard():
            self.handlers = [
                abletonosc.SongHandler(self),
                abletonosc.ApplicationHandler(self),
                abletonosc.ClipHandler(self),
                abletonosc.ClipSlotHandler(self),
                abletonosc.TrackHandler(self),
                abletonosc.DeviceHandler(self),
                abletonosc.ViewHandler(self),
                abletonosc.SceneHandler(self),
                abletonosc.MidiMapHandler(self),
            ]

    def clear_api(self):
        if self.osc_server is not None:
            self.osc_server.clear_handlers()
        for handler in self.handlers:
            try:
                handler.clear_api()
            except Exception:                     # hypnomix patch: one handler's stale listener never keeps the rest
                logger.warning("AbletonOSC: error clearing a handler: %s" % traceback.format_exc())

    def tick(self):
        """
        Called once per 100ms "tick".
        Live's embedded Python implementation does not appear to support threading,
        and beachballs when a thread is started. Instead, this approach allows long-running
        processes such as the OSC server to perform operations.
        """
        # hypnomix patch: whatever happens, the next tick is scheduled, so one error never stops the script
        if getattr(self, "_stopped", False):      # ...but not after disconnect: the socket is closed, Live is letting go
            return
        try:
            logger.debug("Tick...")
            self.osc_server.process()
        except Exception:
            try:
                logger.warning("AbletonOSC: error in tick: %s" % traceback.format_exc())
            except Exception:
                pass
        finally:
            self.schedule_message(1, self.tick)

    def reload_imports(self):
        try:
            importlib.reload(abletonosc.application)
            importlib.reload(abletonosc.clip)
            importlib.reload(abletonosc.clip_slot)
            importlib.reload(abletonosc.device)
            importlib.reload(abletonosc.handler)
            importlib.reload(abletonosc.osc_server)
            importlib.reload(abletonosc.scene)
            importlib.reload(abletonosc.song)
            importlib.reload(abletonosc.track)
            importlib.reload(abletonosc.view)
            importlib.reload(abletonosc)
        except Exception as e:
            exc = traceback.format_exc()
            logging.warning(exc)

        self.clear_api()
        self.init_api()
        logger.info("Reloaded code")

    def disconnect(self):
        # hypnomix patch: every step on its own, and Live's own disconnect always runs (a script that could not
        # bind its port has no server and no log to take down)
        self._stopped = True
        try:
            self.show_message("Disconnecting...")
            logger.info("Disconnecting...")
        except Exception:
            pass
        try:
            self.clear_api()                      # listeners left on Live's objects would fire into a closed socket
        except Exception:
            pass
        try:
            self.stop_logging()
        except Exception:
            pass
        try:
            if self.osc_server is not None:
                self.osc_server.shutdown()
        except Exception:
            pass
        super().disconnect()

    def build_midi_map(self, midi_map_handle):
        """
        Called by Live to build the MIDI map.
        """
        logger.debug("Building MIDI map...")

        for channel, cc in self.midi_mappings.keys():
            parameter = self.midi_mappings[(channel, cc)]
            Live.MidiMap.map_midi_cc(midi_map_handle, parameter, channel, cc, Live.MidiMap.MapMode.absolute, 1)
            logger.debug("Mapped CC %d on channel %d to parameter %s" % (cc, channel, parameter.name))