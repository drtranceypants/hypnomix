import traceback
from .resolve import resolve_track
from typing import Tuple, Any, Callable, Optional
from .handler import AbletonOSCHandler


class TrackHandler(AbletonOSCHandler):
    def __init__(self, manager):
        super().__init__(manager)
        self.class_identifier = "track"

    def init_api(self):
        def create_track_callback(func: Callable,
                                  *args,
                                  include_track_id: bool = False):
            def track_callback(params: Tuple[Any]):
                if params[0] == "*":
                    track_indices = list(range(len(self.song.tracks)))
                else:
                    track_indices = [int(params[0])]

                for track_index in track_indices:
                    track = resolve_track(self.song, track_index)
                    if include_track_id:
                        rv = func(track, *args, tuple([track_index] + params[1:]))
                    else:
                        rv = func(track, *args, tuple(params[1:]))

                    if rv is not None:
                        return (track_index, *rv)

            return track_callback

        methods = [
            "delete_device",
            "stop_all_clips"
        ]
        properties_r = [
            "can_be_armed",
            "fired_slot_index",
            "has_audio_input",
            "has_audio_output",
            "has_midi_input",
            "has_midi_output",
            "is_foldable",
            "is_grouped",
            "is_visible",
            "output_meter_level",
            "output_meter_left",
            "output_meter_right",
            "playing_slot_index",
        ]
        properties_rw = [
            "arm",
            "color",
            "color_index",
            "current_monitoring_state",
            "fold_state",
            "mute",
            "solo",
            "name"
        ]

        for method in methods:
            self.osc_server.add_handler("/live/track/%s" % method,
                                        create_track_callback(self._call_method, method))

        for prop in properties_r + properties_rw:
            self.osc_server.add_handler("/live/track/get/%s" % prop,
                                        create_track_callback(self._get_property, prop))
            self.osc_server.add_handler("/live/track/start_listen/%s" % prop,
                                        create_track_callback(self._start_listen, prop, include_track_id=True))
            self.osc_server.add_handler("/live/track/stop_listen/%s" % prop,
                                        create_track_callback(self._stop_listen, prop, include_track_id=True))
        for prop in properties_rw:
            self.osc_server.add_handler("/live/track/set/%s" % prop,
                                        create_track_callback(self._set_property, prop))

        #--------------------------------------------------------------------------------
        # Volume, panning and send are properties of the track's mixer_device so
        # can't be formulated as normal callbacks that reference properties of track.
        #--------------------------------------------------------------------------------
        mixer_properties_rw = ["volume", "panning"]
        for prop in mixer_properties_rw:
            self.osc_server.add_handler("/live/track/get/%s" % prop,
                                        create_track_callback(self._get_mixer_property, prop))
            self.osc_server.add_handler("/live/track/set/%s" % prop,
                                        create_track_callback(self._set_mixer_property, prop))
            self.osc_server.add_handler("/live/track/start_listen/%s" % prop,
                                        create_track_callback(self._start_mixer_listen, prop, include_track_id=True))
            self.osc_server.add_handler("/live/track/stop_listen/%s" % prop,
                                        create_track_callback(self._stop_mixer_listen, prop, include_track_id=True))

        # hypnomix patch: fader value as Live shows it ("-3.5 dB"), optionally for a
        # hypothetical value, so clients can convert dB <-> fader position exactly.
        def track_get_volume_string(track, params: Tuple[Any] = ()):
            vol = track.mixer_device.volume
            v = float(params[0]) if params else vol.value
            return (v, vol.str_for_value(v))
        self.osc_server.add_handler("/live/track/get/volume_string",
                                    create_track_callback(track_get_volume_string))

        def song_get_return_track_names(params: Tuple[Any] = ()):
            return tuple(t.name for t in self.song.return_tracks)
        self.osc_server.add_handler("/live/song/get/return_track_names", song_get_return_track_names)

        # Still need to fix these
        # Might want to find a better approach that unifies volume and sends
        def track_get_send(track, params: Tuple[Any] = ()):
            send_id, = params
            return send_id, track.mixer_device.sends[send_id].value

        def track_set_send(track, params: Tuple[Any] = ()):
            send_id, value = params
            track.mixer_device.sends[send_id].value = value

        self.osc_server.add_handler("/live/track/get/send", create_track_callback(track_get_send))
        self.osc_server.add_handler("/live/track/set/send", create_track_callback(track_set_send))

        def track_delete_clip(track, params: Tuple[Any]):
            clip_index, = params
            track.clip_slots[clip_index].delete_clip()

        self.osc_server.add_handler("/live/track/delete_clip", create_track_callback(track_delete_clip))

        def track_get_clip_names(track, _):
            return tuple(clip_slot.clip.name if clip_slot.clip else None for clip_slot in track.clip_slots)

        def track_get_clip_lengths(track, _):
            return tuple(clip_slot.clip.length if clip_slot.clip else None for clip_slot in track.clip_slots)

        def track_get_clip_colors(track, _):
            return tuple(clip_slot.clip.color if clip_slot.clip else None for clip_slot in track.clip_slots)

        def track_get_arrangement_clip_names(track, _):
            return tuple(clip.name for clip in track.arrangement_clips)

        def track_get_arrangement_clip_lengths(track, _):
            return tuple(clip.length for clip in track.arrangement_clips)

        def track_get_arrangement_clip_start_times(track, _):
            return tuple(clip.start_time for clip in track.arrangement_clips)

        """
        Returns a list of clip properties, or Nil if clip is empty
        """
        self.osc_server.add_handler("/live/track/get/clips/name", create_track_callback(track_get_clip_names))
        self.osc_server.add_handler("/live/track/get/clips/length", create_track_callback(track_get_clip_lengths))
        self.osc_server.add_handler("/live/track/get/clips/color", create_track_callback(track_get_clip_colors))
        self.osc_server.add_handler("/live/track/get/arrangement_clips/name", create_track_callback(track_get_arrangement_clip_names))
        self.osc_server.add_handler("/live/track/get/arrangement_clips/length", create_track_callback(track_get_arrangement_clip_lengths))
        self.osc_server.add_handler("/live/track/get/arrangement_clips/start_time", create_track_callback(track_get_arrangement_clip_start_times))

        # hypnomix patch: arrangement clip gain (audio clips), end times, warp info — no set reload needed
        def track_get_arrangement_clip_gains(track, _):
            return tuple((clip.gain if clip.is_audio_clip else -1.0) for clip in track.arrangement_clips)
        def track_get_arrangement_clip_gain_strings(track, _):
            return tuple((clip.gain_display_string if clip.is_audio_clip else "") for clip in track.arrangement_clips)
        def track_get_arrangement_clip_end_times(track, _):
            return tuple(clip.end_time for clip in track.arrangement_clips)
        def track_set_arrangement_clip_gain(track, params):
            clip = track.arrangement_clips[int(params[0])]
            clip.gain = float(params[1])
            return (int(params[0]), clip.gain, clip.gain_display_string)
        def track_get_arrangement_clip_gain_string_for(track, params):
            # display string for a hypothetical gain value (lets clients convert dB <-> raw exactly)
            clip = track.arrangement_clips[int(params[0])]
            old = clip.gain; clip.gain = float(params[1]); s = clip.gain_display_string; clip.gain = old
            return (int(params[0]), float(params[1]), s)
        self.osc_server.add_handler("/live/track/get/arrangement_clips/gain", create_track_callback(track_get_arrangement_clip_gains))
        self.osc_server.add_handler("/live/track/get/arrangement_clips/gain_string", create_track_callback(track_get_arrangement_clip_gain_strings))
        self.osc_server.add_handler("/live/track/get/arrangement_clips/end_time", create_track_callback(track_get_arrangement_clip_end_times))
        self.osc_server.add_handler("/live/track/set/arrangement_clip/gain", create_track_callback(track_set_arrangement_clip_gain))
        self.osc_server.add_handler("/live/track/get/arrangement_clips/gain_string_for", create_track_callback(track_get_arrangement_clip_gain_string_for))

        # hypnomix patch: load a stock Live device (by its browser name, e.g. "EQ Eight") onto any track,
        # including the main track (-1) and returns (-2, -3, ...). Appended after the track's last device.
        def track_load_stock_device(track, params):
            import Live
            name = str(params[0])
            browser = Live.Application.get_application().browser

            def find(item, depth):
                for child in item.children:
                    if child.name == name and child.is_loadable:
                        return child
                if depth < 2:
                    for child in item.children:
                        if child.is_folder:
                            hit = find(child, depth + 1)
                            if hit:
                                return hit
                return None

            item = find(browser.audio_effects, 0)
            if item is None:
                return (0, "not found: " + name)
            self.song.view.selected_track = track
            if len(track.devices):
                self.song.view.select_device(track.devices[-1])
            browser.load_item(item)
            return (1, item.name, len(track.devices))
        self.osc_server.add_handler("/live/track/load_stock_device", create_track_callback(track_load_stock_device))

        # hypnomix patch (teacher mode): load an instrument or a drum kit from Live's browser onto a track.
        # params: category ("drums" or "instruments"), the name or part of it (case-insensitive; empty: the first
        # drum kit). Folders are searched three levels deep.
        def track_load_browser_item(track, params):
            import Live
            cat = str(params[0]) if params else "drums"
            want = str(params[1]).lower() if len(params) > 1 else ""
            browser = Live.Application.get_application().browser
            root = browser.drums if cat == "drums" else browser.instruments

            def ok(child):
                n = child.name.lower()
                return want in n if want else "kit" in n

            def find(item, depth):
                for child in item.children:
                    if child.is_loadable and ok(child):
                        return child
                if depth < 3:
                    for child in item.children:
                        if child.is_folder:
                            hit = find(child, depth + 1)
                            if hit:
                                return hit
                return None

            item = find(root, 0)
            if item is None:
                return (0, "not found: " + want)
            self.song.view.selected_track = track
            browser.load_item(item)
            return (1, item.name, len(track.devices))
        self.osc_server.add_handler("/live/track/load_browser_item", create_track_callback(track_load_browser_item))

        # hypnomix patch: what Live would display for a send at a given raw value (for exact-dB sends)
        def track_get_send_string_for(track, params):
            send = track.mixer_device.sends[int(params[0])]
            return (int(params[0]), float(params[1]), send.str_for_value(float(params[1])))
        self.osc_server.add_handler("/live/track/get/send_string_for", create_track_callback(track_get_send_string_for))

        def track_get_num_devices(track, _):
            return len(track.devices),

        def track_get_device_names(track, _):
            return tuple(device.name for device in track.devices)

        def track_get_device_types(track, _):
            return tuple(device.type for device in track.devices)

        def track_get_device_class_names(track, _):
            return tuple(device.class_name for device in track.devices)

        def track_get_device_can_have_chains(track, _):
            return tuple(device.can_have_chains for device in track.devices)

        """
         - name: the device's human-readable name
         - type: 0 = audio_effect, 1 = instrument, 2 = midi_effect
         - class_name: e.g. Operator, Reverb, AuPluginDevice, PluginDevice, InstrumentGroupDevice
        """
        self.osc_server.add_handler("/live/track/get/num_devices", create_track_callback(track_get_num_devices))
        self.osc_server.add_handler("/live/track/get/devices/name", create_track_callback(track_get_device_names))
        self.osc_server.add_handler("/live/track/get/devices/type", create_track_callback(track_get_device_types))
        self.osc_server.add_handler("/live/track/get/devices/class_name", create_track_callback(track_get_device_class_names))
        self.osc_server.add_handler("/live/track/get/devices/can_have_chains", create_track_callback(track_get_device_can_have_chains))

        #--------------------------------------------------------------------------------
        # Track: Output routing.
        # An output route has a type (e.g. "Ext. Out") and a channel (e.g. "1/2").
        # Since Live 10, both of these need to be set by reference to the appropriate
        # item in the available_output_routing_types vector.
        #--------------------------------------------------------------------------------
        def track_get_available_output_routing_types(track, _):
            return tuple([routing_type.display_name for routing_type in track.available_output_routing_types])
        def track_get_available_output_routing_channels(track, _):
            return tuple([routing_channel.display_name for routing_channel in track.available_output_routing_channels])
        def track_get_output_routing_type(track, _):
            return track.output_routing_type.display_name,
        def track_set_output_routing_type(track, params):
            type_name = str(params[0])
            for routing_type in track.available_output_routing_types:
                if routing_type.display_name == type_name:
                    track.output_routing_type = routing_type
                    return
            self.logger.warning("Couldn't find output routing type: %s" % type_name)
        def track_get_output_routing_channel(track, _):
            return track.output_routing_channel.display_name,
        def track_set_output_routing_channel(track, params):
            channel_name = str(params[0])
            for channel in track.available_output_routing_channels:
                if channel.display_name == channel_name:
                    track.output_routing_channel = channel
                    return
            self.logger.warning("Couldn't find output routing channel: %s" % channel_name)

        self.osc_server.add_handler("/live/track/get/available_output_routing_types", create_track_callback(track_get_available_output_routing_types))
        self.osc_server.add_handler("/live/track/get/available_output_routing_channels", create_track_callback(track_get_available_output_routing_channels))
        self.osc_server.add_handler("/live/track/get/output_routing_type", create_track_callback(track_get_output_routing_type))
        self.osc_server.add_handler("/live/track/set/output_routing_type", create_track_callback(track_set_output_routing_type))
        self.osc_server.add_handler("/live/track/get/output_routing_channel", create_track_callback(track_get_output_routing_channel))
        self.osc_server.add_handler("/live/track/set/output_routing_channel", create_track_callback(track_set_output_routing_channel))

        #--------------------------------------------------------------------------------
        # Track: Input routing.
        #--------------------------------------------------------------------------------
        def track_get_available_input_routing_types(track, _):
            return tuple([routing_type.display_name for routing_type in track.available_input_routing_types])
        def track_get_available_input_routing_channels(track, _):
            return tuple([routing_channel.display_name for routing_channel in track.available_input_routing_channels])
        def track_get_input_routing_type(track, _):
            return track.input_routing_type.display_name,
        def track_set_input_routing_type(track, params):
            type_name = str(params[0])
            for routing_type in track.available_input_routing_types:
                if routing_type.display_name == type_name:
                    track.input_routing_type = routing_type
                    return
            self.logger.warning("Couldn't find input routing type: %s" % type_name)
        def track_get_input_routing_channel(track, _):
            return track.input_routing_channel.display_name,
        def track_set_input_routing_channel(track, params):
            channel_name = str(params[0])
            for channel in track.available_input_routing_channels:
                if channel.display_name == channel_name:
                    track.input_routing_channel = channel
                    return
            self.logger.warning("Couldn't find input routing channel: %s" % channel_name)

        self.osc_server.add_handler("/live/track/get/available_input_routing_types", create_track_callback(track_get_available_input_routing_types))
        self.osc_server.add_handler("/live/track/get/available_input_routing_channels", create_track_callback(track_get_available_input_routing_channels))
        self.osc_server.add_handler("/live/track/get/input_routing_type", create_track_callback(track_get_input_routing_type))
        self.osc_server.add_handler("/live/track/set/input_routing_type", create_track_callback(track_set_input_routing_type))
        self.osc_server.add_handler("/live/track/get/input_routing_channel", create_track_callback(track_get_input_routing_channel))
        self.osc_server.add_handler("/live/track/set/input_routing_channel", create_track_callback(track_set_input_routing_channel))

    def _set_mixer_property(self, target, prop, params: Tuple) -> None:
        parameter_object = getattr(target.mixer_device, prop)
        self.logger.info("Setting property for %s: %s (new value %s)" % (self.class_identifier, prop, params[0]))
        parameter_object.value = params[0]

    def _get_mixer_property(self, target, prop, params: Optional[Tuple] = ()) -> Tuple[Any]:
        parameter_object = getattr(target.mixer_device, prop)
        self.logger.info("Getting property for %s: %s = %s" % (self.class_identifier, prop, parameter_object.value))
        return parameter_object.value,

    def _start_mixer_listen(self, target, prop, params: Optional[Tuple] = ()) -> None:
        parameter_object = getattr(target.mixer_device, prop)
        def property_changed_callback():
            try:     # hypnomix patch: an error here must not travel into Live's listener dispatcher
                value = parameter_object.value
                self.logger.info("Property %s changed of %s %s: %s" % (prop, self.class_identifier, str(params), value))
                osc_address = "/live/%s/get/%s" % (self.class_identifier, prop)
                self.osc_server.send(osc_address, (*params, value,))
            except Exception:
                self.logger.warning("AbletonOSC: listener error: %s" % traceback.format_exc())

        listener_key = (prop, tuple(params))
        if listener_key in self.listener_functions:
            self._stop_mixer_listen(target, prop, params)

        self.logger.info("Adding listener for %s %s, property: %s" % (self.class_identifier, str(params), prop))

        parameter_object.add_value_listener(property_changed_callback)
        self.listener_functions[listener_key] = property_changed_callback
        self.listener_removers[listener_key] = lambda: parameter_object.remove_value_listener(property_changed_callback)
        #--------------------------------------------------------------------------------
        # Immediately send the current value
        #--------------------------------------------------------------------------------
        property_changed_callback()

    def _stop_mixer_listen(self, target, prop, params: Optional[Tuple[Any]] = ()) -> None:
        parameter_object = getattr(target.mixer_device, prop)
        listener_key = (prop, tuple(params))
        if listener_key in self.listener_functions:
            self.logger.info("Removing listener for %s %s, property %s" % (self.class_identifier, str(params), prop))
            listener_function = self.listener_functions[listener_key]
            try:
                parameter_object.remove_value_listener(listener_function)
            except Exception as e:      # hypnomix patch: already gone (the track was deleted): benign
                self.logger.info("Exception whilst removing listener (likely benign): %s" % e)
            del self.listener_functions[listener_key]
            self.listener_removers.pop(listener_key, None)
        else:
            self.logger.warning("No listener function found for property: %s (%s)" % (prop, str(params)))
