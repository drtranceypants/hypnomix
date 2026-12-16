from typing import Tuple, Any, Callable
from .constants import OSC_LISTEN_PORT, OSC_RESPONSE_PORT
from ..pythonosc.osc_message import OscMessage, ParseError
from ..pythonosc.osc_bundle import OscBundle
from ..pythonosc.osc_message_builder import OscMessageBuilder, BuildError

import re
import errno
import socket
import logging
import traceback
import time

# hypnomix patch: most work done per tick, so a flood of datagrams cannot hold Live's main thread
MAX_DATAGRAMS_PER_TICK = 200
MAX_SECONDS_PER_TICK = 0.005

class OSCServer:
    def __init__(self,
                 local_addr: Tuple[str, int] = ('127.0.0.1', OSC_LISTEN_PORT),  # hypnomix patch: localhost only
                 remote_addr: Tuple[str, int] = ('127.0.0.1', OSC_RESPONSE_PORT)):
        """
        Class that handles OSC server responsibilities, including support for sending
        reply messages.

        Implemented because pythonosc's OSC server causes a beachball when handling
        incoming messages. To investigate, as it would be ultimately better not to have
        to roll our own.

        Args:
            local_addr: Local address and port to listen on.
                        By default, binds to the wildcard address 0.0.0.0, which means listening on
                        every available local IPv4 interface (including 127.0.0.1).
            remote_addr: Remote address to send replies to, by default. Can be overridden in send().
        """

        self._local_addr = local_addr
        self._remote_addr = remote_addr
        self._response_port = remote_addr[1]

        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.setblocking(0)
        self._closed = False
        try:
            # hypnomix patch: on Windows a reply sent to a port nobody listens on any more comes back as a
            # "connection reset" on the NEXT recvfrom. With listeners still firing at a client that has gone,
            # those resets would be all the server ever reads. Ask Windows not to report them at all.
            if hasattr(socket, "SIO_UDP_CONNRESET"):
                self._socket.ioctl(socket.SIO_UDP_CONNRESET, False)
        except (OSError, ValueError, AttributeError):
            pass
        try:
            self._socket.bind(self._local_addr)
        except Exception:
            self._closed = True
            self._socket.close()                  # hypnomix patch: a port that is taken leaves no open socket behind
            raise
        self._callbacks = {}
        self._current_reply = None      # hypnomix patch: reply address of the request being answered right now
        self._clock = time.monotonic

        self.logger = logging.getLogger("abletonosc")
        self.logger.info("Starting OSC server (local %s, response port %d)",
                         str(self._local_addr), self._response_port)

    def add_handler(self, address: str, handler: Callable) -> None:
        """
        Add an OSC handler.

        Args:
            address: The OSC address string
            handler: A handler function, with signature:
                     params: Tuple[Any, ...]
        """
        self._callbacks[address] = handler

    def clear_handlers(self) -> None:
        """
        Remove all existing OSC handlers.
        """
        self._callbacks = {}

    def send(self,
             address: str,
             params: Tuple = (),
             remote_addr: Tuple[str, int] = None) -> None:
        """
        Send an OSC message.

        Args:
            address: The OSC address (e.g. /frequency)
            params: A tuple of zero or more OSC params
            remote_addr: The remote address to send to, as a 2-tuple (hostname, port).
                         If None, uses the default remote address.
        """
        if getattr(self, "_closed", False):       # hypnomix patch: a listener firing after disconnect has nowhere to send
            return
        msg_builder = OscMessageBuilder(address)
        for param in params:
            msg_builder.add_arg(param)

        try:
            msg = msg_builder.build()
            if remote_addr is None:
                remote_addr = self._current_reply or self._remote_addr
            self._socket.sendto(msg.dgram, remote_addr)
        except BuildError:
            self.logger.error("AbletonOSC: OSC build error: %s" % (traceback.format_exc()))
        except OSError as e:
            # hypnomix patch: a reply that cannot be sent (too long for one datagram, no buffer space, the
            # network gone) must not travel into the handler or into Live's listener dispatcher. It is not
            # logged as an error either: the error log is itself relayed over this socket.
            self.logger.warning("AbletonOSC: could not send %s (%s)" % (address, e))

    def process_message(self, message, remote_addr):
        if "start_listen" in message.address:
            # hypnomix patch: later listener updates go to whoever asked for them, not to whoever sent last
            self._remote_addr = (remote_addr[0], OSC_RESPONSE_PORT)
        if message.address in self._callbacks:
            callback = self._callbacks[message.address]
            rv = callback(message.params)

            if rv is not None:
                assert isinstance(rv, tuple)
                remote_hostname, _ = remote_addr
                response_addr = (remote_hostname, self._response_port)
                self.send(address=message.address,
                          params=rv,
                          remote_addr=response_addr)
        elif "*" in message.address:
            regex = message.address.replace("*", "[^/]+")
            for callback_address, callback in self._callbacks.items():
                if re.match(regex, callback_address):
                    try:
                        rv = callback(message.params)
                    except ValueError:
                        #--------------------------------------------------------------------------------
                        # Don't throw errors for queries that require more arguments
                        # (e.g. /live/track/get/send with no args)
                        #--------------------------------------------------------------------------------
                        continue
                    except AttributeError:
                        #--------------------------------------------------------------------------------
                        # Don't throw errors when trying to create listeners for properties that can't
                        # be listened for (e.g. can_be_armed, is_foldable)
                        #--------------------------------------------------------------------------------
                        continue
                    if rv is not None:
                        assert isinstance(rv, tuple)
                        remote_hostname, _ = remote_addr
                        response_addr = (remote_hostname, self._response_port)
                        self.send(address=callback_address,
                                  params=rv,
                                  remote_addr=response_addr)
        else:
            self.logger.error("AbletonOSC: Unknown OSC address: %s" % message.address)

    def process_bundle(self, bundle, remote_addr):
        for i in bundle:
            if OscBundle.dgram_is_bundle(i.dgram):
                self.process_bundle(i, remote_addr)
            else:
                self.process_message(i, remote_addr)

    def parse_bundle(self, data, remote_addr):
        if OscBundle.dgram_is_bundle(data):
            try:
                bundle = OscBundle(data)
                self.process_bundle(bundle, remote_addr)
            except ParseError:
                self.logger.error("AbletonOSC: Error parsing OSC bundle: %s" % (traceback.format_exc()))
        else:
            try:
                message = OscMessage(data)
                self.process_message(message, remote_addr)
            except ParseError:
                self.logger.error("AbletonOSC: Error parsing OSC message: %s" % (traceback.format_exc()))

    def process(self) -> None:
        """
        Synchronously process all data queued on the OSC socket.
        """
        if getattr(self, "_closed", False):
            return
        started, handled = self._clock(), 0
        while handled < MAX_DATAGRAMS_PER_TICK and self._clock() - started < MAX_SECONDS_PER_TICK:
            #--------------------------------------------------------------------------------
            # Loop until no more data is available.
            # hypnomix patch: each datagram is read and handled on its own, so one bad request
            # (or one Windows "connection reset") never holds back the requests queued behind it.
            #--------------------------------------------------------------------------------
            try:
                data, remote_addr = self._socket.recvfrom(65536)
            except socket.error as e:
                code = getattr(e, "errno", None)
                if code == errno.ECONNRESET or getattr(e, "winerror", None) == 10054:
                    #--------------------------------------------------------------------------------
                    # Benign on Windows: an earlier reply went to a port that is closed. It is one
                    # queued notice, not the end of the data: count it and read on.
                    #--------------------------------------------------------------------------------
                    handled += 1
                    self.logger.debug("AbletonOSC: Non-fatal socket error: %s" % e)
                    continue
                if code in (errno.EAGAIN, errno.EWOULDBLOCK) or isinstance(e, BlockingIOError):
                    #--------------------------------------------------------------------------------
                    # No more data on the non-blocking socket.
                    #--------------------------------------------------------------------------------
                    break
                #--------------------------------------------------------------------------------
                # Something more serious has happened
                #--------------------------------------------------------------------------------
                self.logger.warning("AbletonOSC: Socket error: %s" % (traceback.format_exc()))
                break
            handled += 1
            #--------------------------------------------------------------------------------
            # hypnomix patch: anything sent while this request is handled (answers, errors, the first
            # value of a listener) goes to the sender of this request. The default address for
            # later listener updates is only changed by a start_listen request (process_message).
            #--------------------------------------------------------------------------------
            try:
                self._current_reply = (remote_addr[0], OSC_RESPONSE_PORT)
                self.parse_bundle(data, remote_addr)
            except Exception as e:
                # logged while the reply address is still this sender's, so /live/error reaches who asked
                self.logger.error("AbletonOSC: Error handling OSC message: %s" % e)
                self.logger.warning("AbletonOSC: %s" % traceback.format_exc())
            finally:
                self._current_reply = None

    def shutdown(self) -> None:
        """
        Shutdown the server network sockets.
        """
        self._closed = True                       # hypnomix patch: a tick or a listener after this is a no-op
        try:
            self._socket.close()
        except OSError:
            pass
