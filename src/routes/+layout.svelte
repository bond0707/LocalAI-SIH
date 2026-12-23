<script lang="ts">
	import {
		browserSessionChanged,
		setBrowserLogin,
		startBrowserSession
	} from '$lib/utils/browserSession';
	import { io } from 'socket.io-client';
	import { spring } from 'svelte/motion';
	import { MAX_INPUT } from '$lib/pyodide/pyodideSandboxHost';
	import { createPyodideWorker, pythonPackages } from '$lib/pyodide/createPyodideWorker';
	import { Toaster, toast } from 'svelte-sonner';

	let loadingProgress = spring(0, {
		stiffness: 0.05
	});

	import { onMount, tick, setContext, onDestroy } from 'svelte';
	import {
		config,
		user,
		settings,
		theme,
		WEBUI_NAME,
		WEBUI_VERSION,
		WEBUI_DEPLOYMENT_ID,
		mobile,
		socket,
		socketConnected,
		chatId,
		tags,
		temporaryChatEnabled,
		isLastActiveTab,
		isApp,
		toolServers,
		playingNotificationSound,
		type ChannelSummary,
		channels,
		channelId,
		terminalServers,
		showControls,
		showFileNavPath,
		showFileNavDir,
		pyodideWorker
	} from '$lib/stores';
	import { refreshChatList } from '$lib/stores/chatList';
	import { getFileContentById } from '$lib/apis/files';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { beforeNavigate } from '$app/navigation';
	import { guardLocalNavigation } from '$lib/utils/localLink';
	import { updated } from '$app/state';

	import i18n, { initI18n, getLanguages, changeLanguage } from '$lib/i18n';

	import '../tailwind.css';
	import '../app.css';
	import 'tippy.js/dist/tippy.css';

	import { getBackendConfig, getVersion } from '$lib/apis';
	import { getSessionUser, updateUserTimezone, userSignOut } from '$lib/apis/auths';
	import { getAllTags } from '$lib/apis/chats';
	import { isTemporaryChatId } from '$lib/utils/chatId';
	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import {
		bestMatchingLanguage,
		cleanText,
		displayFileHandler,
		getUserTimezone,
		removeAllDetails
	} from '$lib/utils';
	import { setTextScale } from '$lib/utils/text-scale';

	import NotificationToast from '$lib/components/NotificationToast.svelte';
	import AppSidebar from '$lib/components/app/AppSidebar.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import { getOutputText } from '$lib/components/chat/Messages/structuredOutput';
	import { getUserSettings } from '$lib/apis/users';
	import dayjs from 'dayjs';
	import { getChannels } from '$lib/apis/channels';

	const unregisterServiceWorkers = async () => {
		if ('serviceWorker' in navigator) {
			try {
				const registrations = await navigator.serviceWorker.getRegistrations();
				await Promise.all(registrations.map((r) => r.unregister()));
				return true;
			} catch (error) {
				console.error('Error unregistering service workers:', error);
				return false;
			}
		}
		return false;
	};

	// handle frontend updates (https://svelte.dev/docs/kit/configuration#version)
	beforeNavigate(async ({ willUnload, to }) => {
		if (updated.current && !willUnload && to?.url) {
			await unregisterServiceWorkers();
			location.href = to.url.href;
		}
	});

	setContext('i18n', i18n);

	const bc = new BroadcastChannel('active-tab-channel');

	let loaded = false;
	let tokenTimer: ReturnType<typeof setInterval> | null = null;
	let isAuthRedirectInProgress = false;

	let showRefresh = false;

	let heartbeatInterval: ReturnType<typeof setInterval> | null = null;
	let disconnectToastTimer: ReturnType<typeof setInterval> | null = null;
	let disconnectWarningShown = false;
	let pageIsVisible = true;
	let pageWasHidden = false;
	let lastVisibleAt = Date.now();
	let disconnectReason: string | null = null;

	const BREAKPOINT = 768;
	const DISCONNECT_TOAST_DELAY_MS = 2000;
	const RECENT_RESUME_GRACE_MS = 8000;
	const RESUME_DISCONNECT_REASONS = new Set(['ping timeout', 'transport close', 'transport error']);

	const clearDisconnectToastTimer = () => {
		if (disconnectToastTimer) {
			clearTimeout(disconnectToastTimer);
			disconnectToastTimer = null;
		}
	};

	const recentlyResumed = () =>
		pageWasHidden && Date.now() - lastVisibleAt < RECENT_RESUME_GRACE_MS;

	const isLikelyResumeDisconnect = (reason: string | null) => {
		return (!pageIsVisible || recentlyResumed()) && RESUME_DISCONNECT_REASONS.has(reason ?? '');
	};

	const scheduleDisconnectToast = () => {
		clearDisconnectToastTimer();

		const resumeDelay = isLikelyResumeDisconnect(disconnectReason)
			? Math.max(RECENT_RESUME_GRACE_MS - (Date.now() - lastVisibleAt), 0)
			: 0;

		disconnectToastTimer = setTimeout(() => {
			disconnectToastTimer = null;

			if ($socket?.connected || !pageIsVisible || isLikelyResumeDisconnect(disconnectReason)) {
				return;
			}

			disconnectWarningShown = true;
			toast.warning($i18n.t('Connection lost. Reconnecting...'));
		}, resumeDelay + DISCONNECT_TOAST_DELAY_MS);
	};

	const setupSocket = async (enableWebsocket: boolean) => {
		const _socket = io(`${WEBUI_BASE_URL}` || undefined, {
			autoConnect: false,
			reconnection: true,
			reconnectionDelay: 1000,
			reconnectionDelayMax: 5000,
			randomizationFactor: 0.5,
			path: '/ws/socket.io',
			transports: enableWebsocket ? ['websocket'] : ['polling', 'websocket'],
			auth: { token: localStorage.token }
		});
		await socket.set(_socket);

		_socket.on('connect_error', (err) => {
			console.log('connect_error', err);
		});

		let hasConnectedOnce = false;

		_socket.on('connect', async () => {
			console.log('connected', _socket.id);

			// Cancel any pending disconnect toast if we reconnected quickly
			clearDisconnectToastTimer();

			if (hasConnectedOnce) {
				socketConnected.set(true);
				// Only show "Reconnected" if the user actually saw the disconnect warning
				if (disconnectWarningShown) {
					toast.success($i18n.t('Reconnected'));
				}
			}
			disconnectWarningShown = false;
			disconnectReason = null;
			hasConnectedOnce = true;

			const res = await getVersion(localStorage.token);

			const deploymentId = res?.deployment_id ?? null;
			const version = res?.version ?? null;

			if (version !== null || deploymentId !== null) {
				if (
					($WEBUI_VERSION !== null && version !== $WEBUI_VERSION) ||
					($WEBUI_DEPLOYMENT_ID !== null && deploymentId !== $WEBUI_DEPLOYMENT_ID)
				) {
					await unregisterServiceWorkers();
					location.href = location.href;
					return;
				}
			}

			heartbeatInterval = setInterval(
				() => {
					if (_socket.connected) {
						console.log('Sending heartbeat');
						_socket.emit('heartbeat', {});
					}
				},
				($config?.features?.websocket_heartbeat_interval ?? 30) * 1000
			);

			if (deploymentId !== null) {
				WEBUI_DEPLOYMENT_ID.set(deploymentId);
			}

			if (version !== null) {
				WEBUI_VERSION.set(version);
				window.WEBUI_VERSION = version;
			}

			console.log('version', version);

			if (localStorage.getItem('token')) {
				// Emit user-join event with auth token
				_socket.emit('user-join', { auth: { token: localStorage.token } });
			} else {
				console.warn('No token found in localStorage, user-join event not emitted');
			}
		});

		_socket.on('reconnect_attempt', (attempt) => {
			console.log('reconnect_attempt', attempt);
		});

		_socket.on('reconnect_failed', () => {
			console.log('reconnect_failed');
		});

		_socket.on('disconnect', async (reason, details) => {
			console.log(`Socket ${_socket.id} disconnected due to ${reason}`);
			socketConnected.set(false);
			disconnectReason = reason;
			disconnectWarningShown = false;

			// Delay visible warnings while mobile browsers resume suspended tabs.
			if (isLikelyResumeDisconnect(reason)) {
				clearDisconnectToastTimer();
			} else {
				scheduleDisconnectToast();
			}

			if (heartbeatInterval) {
				clearInterval(heartbeatInterval);
				heartbeatInterval = null;
			}

			if (reason === 'io server disconnect' && localStorage.token) {
				// Revocation, session expiry or an account change needs a fresh session check.
				const session = await getSessionUser(localStorage.token).catch(() => null);
				if (browserSessionChanged()) return;
				if (session) _socket.connect();
				else {
					setBrowserLogin(null);
					location.replace('/auth');
				}
			}

			if (details) {
				console.log('Additional details:', details);
			}
		});
	};

	// Never share execution state across users or conversations.
	let sandboxScope = '';
	$: if (sandboxScope !== [$user?.id, $chatId].join('/')) {
		sandboxScope = [$user?.id, $chatId].join('/');
		$pyodideWorker?.terminate();
		pyodideWorker.set(null);
	}

	const executePythonAsWorker = async (
		id: string,
		code: string,
		cb: ((output: { stdout?: string; stderr?: string; result?: string }) => void) | undefined,
		files: { id?: string; filename?: string; name?: string }[] = []
	) => {
		// A background chat must never inherit files from the visible conversation.
		const worker = createPyodideWorker();
		try {
			const inputs = [];
			let size = 0;
			if (!Array.isArray(files) || files.length > 100) throw new Error('Invalid input list.');
			for (const file of files) {
				if (!file?.id || !/^[a-zA-Z0-9_-]{1,128}$/.test(file.id)) continue;
				const content = await getFileContentById(file.id);
				size += content?.byteLength ?? 0;
				if (size > MAX_INPUT) {
					worker.terminate();
					cb?.({ stderr: 'Python inputs exceed 20 MiB.' });
					return;
				}
				if (content) inputs.push({ name: file.filename || file.name || 'file', data: content });
			}
			worker.onmessage = ({ data }) => {
				worker.terminate();
				cb?.({ stdout: data.stdout, stderr: data.stderr, result: data.result });
			};
			worker.postMessage({
				type: 'execute',
				id,
				code,
				packages: pythonPackages(code),
				files: inputs
			});
		} catch (error) {
			worker.terminate();
			cb?.({ stderr: 'Unable to prepare the local Python inputs.' });
		}
	};

	type ChatEvent = {
		chat_id: string;
		internal?: boolean;
		data?: {
			type?: string;
			data?: {
				session_id?: string;
				id?: string;
				code?: string;
				files?: Parameters<typeof executePythonAsWorker>[3];
				title?: string;
				minutes_until?: number;
				done?: boolean;
				content?: string;
				output?: Parameters<typeof getOutputText>[0];
			};
		};
	};
	const chatEventHandler = async (
		event: ChatEvent,
		cb?: (reply: Record<string, unknown>) => void
	) => {
		const chat = $page.url.pathname.includes(`/c/${event.chat_id}`);

		// Skip events from temporary chats that are not the current chat.
		// This prevents notifications from being sent to other tabs/devices
		// for privacy, since temporary chats are not meant to be persisted or visible elsewhere.
		const isTemporaryChat = isTemporaryChatId(event.chat_id);
		if (isTemporaryChat && event.chat_id !== $chatId) {
			return;
		}

		const isInBackground = document.visibilityState !== 'visible';

		await tick();
		const type = event?.data?.type ?? null;
		const data = event?.data?.data ?? null;

		// Calendar alerts are not chat-scoped, handle before chat_id checks
		if (type === 'calendar:alert' && typeof data?.minutes_until === 'number') {
			const timeStr =
				data.minutes_until <= 0
					? $i18n.t('Starting now')
					: data.minutes_until === 1
						? $i18n.t('Starting in 1 minute')
						: $i18n.t('Starting in {{count}} minutes', { count: data.minutes_until });

			toast.custom(NotificationToast, {
				componentProps: {
					onClick: () => {
						goto('/calendar');
					},
					title: data.title,
					content: timeStr
				},
				duration: 30000,
				unstyled: true
			});

			if ($isLastActiveTab) {
				if (
					$settings?.notificationEnabled &&
					'Notification' in window &&
					Notification.permission === 'granted'
				) {
					new Notification($WEBUI_NAME, {
						body: $i18n.t('Open the app to view the update.'),
						// LICENSE covers this Open WebUI notification identifier.
						// Do not alter, remove, obscure, or replace it except as LICENSE permits:
						// https://docs.openwebui.com/license.
						icon: `${WEBUI_BASE_URL}/static/favicon.png`
					});
				}
			}
			return;
		}

		// Session-targeted RPC calls (code execution, tool calls, direct completion)
		// must ALWAYS be processed regardless of active chat or tab visibility,
		// because the backend's sio.call blocks waiting for our callback response.
		if ($socket?.id && data?.session_id === $socket.id) {
			if (type === 'execute:python' && data.id && typeof data.code === 'string') {
				executePythonAsWorker(data.id, data.code, cb, data.files || []);
				return;
			} else if (type === 'execute:tool' || type === 'request:chat:completion') {
				cb?.({ error: 'Direct connections are disabled on this server.' });
				return;
			}
		}

		if (
			!event?.internal &&
			((event.chat_id !== $chatId && !$temporaryChatEnabled) || isInBackground)
		) {
			if (type === 'chat:completion' && data) {
				const { done, content, output, title } = data;
				const displayTitle = title || $i18n.t('New Chat');
				const contentPreview = cleanText(removeAllDetails(getOutputText(output) || content || ''));

				if (done) {
					if (
						($settings?.notificationSound ?? true) &&
						($settings?.notificationSoundAlways ?? false)
					) {
						playingNotificationSound.set(true);

						const audio = new Audio(`/audio/notification.mp3`);
						audio
							.play()
							.catch(() => {})
							.finally(() => {
								// Ensure the global state is reset after the sound finishes
								playingNotificationSound.set(false);
							});
					}

					if ($isLastActiveTab) {
						if (
							$settings?.notificationEnabled &&
							'Notification' in window &&
							Notification.permission === 'granted'
						) {
							new Notification($WEBUI_NAME, {
								body: $i18n.t('Open the app to view the update.'),
								// LICENSE covers this Open WebUI notification identifier.
								// Do not alter, remove, obscure, or replace it except as LICENSE permits:
								// https://docs.openwebui.com/license.
								icon: `${WEBUI_BASE_URL}/static/favicon.png`
							});
						}
					}

					toast.custom(NotificationToast, {
						componentProps: {
							onClick: () => {
								goto(`/c/${event.chat_id}`);
							},
							content: contentPreview,
							title: displayTitle
						},
						duration: 15000,
						unstyled: true
					});
				}
			} else if (type === 'chat:title') {
				await refreshChatList(localStorage.token);
			} else if (type === 'chat:tags') {
				tags.set(await getAllTags(localStorage.token));
			}
		}
	};

	const channelEventHandler = async (event: {
		channel_id: string;
		created_at?: number;
		channel?: ChannelSummary;
		user?: { id: string };
		data?: { type: string; data?: { user?: { id: string; name?: string }; content?: string } };
	}) => {
		if (!$config?.features?.enable_channels) return;
		if (event.data?.type === 'typing') {
			return;
		}

		// handle channel created event
		if (event.data?.type === 'channel:created') {
			const res = await getChannels(localStorage.token).catch(async (error) => {
				return null;
			});

			if (res) {
				await channels.set(
					res.sort(
						(a: ChannelSummary, b: ChannelSummary) =>
							['', null, 'group', 'dm'].indexOf(a.type) - ['', null, 'group', 'dm'].indexOf(b.type)
					)
				);
			}

			return;
		}

		// check url path
		const channel = $page.url.pathname.includes(`/channels/${event.channel_id}`);

		const isInBackground = document.visibilityState !== 'visible';

		if ((!channel || isInBackground) && event?.user?.id !== $user?.id) {
			await tick();
			const type = event?.data?.type ?? null;
			const data = event?.data?.data ?? null;

			if ($channels) {
				if ($channels.find((ch) => ch.id === event.channel_id) && $channelId !== event.channel_id) {
					channels.set(
						$channels.map((ch) => {
							if (ch.id === event.channel_id) {
								if (type === 'message') {
									return {
										...ch,
										unread_count: (ch.unread_count ?? 0) + 1,
										last_message_at: event.created_at
									};
								}
							}
							return ch;
						})
					);
				} else {
					const res = await getChannels(localStorage.token).catch(async (error) => {
						return null;
					});

					if (res) {
						await channels.set(
							res.sort(
								(a: ChannelSummary, b: ChannelSummary) =>
									['', null, 'group', 'dm'].indexOf(a.type) -
									['', null, 'group', 'dm'].indexOf(b.type)
							)
						);
					}
				}
			}

			if (type === 'message') {
				const title = `${data?.user?.name}${event?.channel?.type !== 'dm' ? ` (#${event?.channel?.name})` : ''}`;

				if ($isLastActiveTab) {
					if (
						$settings?.notificationEnabled &&
						'Notification' in window &&
						Notification.permission === 'granted'
					) {
						// LICENSE covers this Open WebUI notification identifier.
						// Do not alter, remove, obscure, or replace it except as LICENSE permits:
						// https://docs.openwebui.com/license.
						new Notification($WEBUI_NAME, {
							body: $i18n.t('Open the app to view the update.'),
							icon: `${WEBUI_API_BASE_URL}/users/${data?.user?.id}/profile/image`
						});
					}
				}

				toast.custom(NotificationToast, {
					componentProps: {
						onClick: () => {
							goto(`/channels/${event.channel_id}`);
						},
						content: data?.content,
						title: `${title}`
					},
					duration: 15000,
					unstyled: true
				});
			}
		}
	};

	const TOKEN_EXPIRY_BUFFER = 60; // seconds
	const resolveFetchUrl = (input: RequestInfo | URL) => {
		if (input instanceof Request) {
			return new URL(input.url, window.location.origin);
		}

		return new URL(input, window.location.origin);
	};

	const resolveFetchHeaders = (input: RequestInfo | URL, init?: RequestInit) => {
		if (init?.headers) {
			return new Headers(init.headers);
		}

		if (input instanceof Request) {
			return input.headers;
		}

		return new Headers();
	};

	const isAuthenticatedBackendFetch = (input: RequestInfo | URL, init?: RequestInit) => {
		try {
			const requestUrl = resolveFetchUrl(input);
			const backendOrigin = new URL(WEBUI_BASE_URL || '/', window.location.origin).origin;

			return (
				requestUrl.origin === backendOrigin && resolveFetchHeaders(input, init).has('authorization')
			);
		} catch {
			return false;
		}
	};

	const clearExpiredSession = () => {
		if (isAuthRedirectInProgress || browserSessionChanged()) {
			return;
		}

		isAuthRedirectInProgress = true;
		if (tokenTimer) {
			clearInterval(tokenTimer);
			tokenTimer = null;
		}
		user.set(undefined);
		void userSignOut()
			.catch(() => null)
			.finally(() => location.replace('/auth'));
		toast.error($i18n.t('Session expired. Please sign in again.'));
	};

	const isCurrentSessionUnauthorized = async (originalFetch: typeof window.fetch) => {
		return originalFetch(`${WEBUI_API_BASE_URL}/auths/`, {
			method: 'GET',
			headers: {
				'Content-Type': 'application/json',
				Authorization: `Bearer ${localStorage.token}`
			},
			credentials: 'include'
		})
			.then((res) => res.status === 401)
			.catch(() => false);
	};

	const checkTokenExpiry = async () => {
		const exp = $user?.expires_at; // token expiry time in unix timestamp
		const now = Math.floor(Date.now() / 1000); // current time in unix timestamp

		if (!exp) {
			// If no expiry time is set, do nothing
			return;
		}

		if (now >= exp - TOKEN_EXPIRY_BUFFER) {
			clearExpiredSession();
		}
	};

	onMount(() =>
		guardLocalNavigation(() => toast.info('External links are unavailable in offline mode.'))
	);

	onMount(() => {
		let disposed = false;
		let stopProgress: (() => void) | undefined;
		let playGreeting: (() => void) | undefined;
		startBrowserSession();
		const checkTabSession = () => {
			if (!browserSessionChanged()) return false;
			// Another tab signed out or signed in. Drop in-memory chat state
			// without calling signout against the replacement account.
			document.documentElement.style.visibility = 'hidden';
			sessionStorage.clear();
			$socket?.disconnect();
			window.location.replace('/auth');
			return true;
		};
		window.addEventListener('storage', checkTabSession);
		window.addEventListener('pageshow', checkTabSession);
		const previousFetch = window.fetch;
		const originalFetch = previousFetch.bind(window);
		const localFetch: typeof window.fetch = async (input, init) => {
			if (checkTabSession()) throw new DOMException('Session changed', 'AbortError');
			const resource = new URL(input instanceof Request ? input.url : String(input), location.href);
			if (resource.protocol !== 'data:' && resource.origin !== location.origin) {
				throw new TypeError('Only local application requests are available.');
			}
			const response = await originalFetch(input, init);

			if (
				response.status === 401 &&
				!browserSessionChanged() &&
				localStorage.token &&
				isAuthenticatedBackendFetch(input, init) &&
				(await isCurrentSessionUnauthorized(originalFetch)) &&
				!browserSessionChanged()
			) {
				clearExpiredSession();
			}

			return response;
		};
		window.fetch = localFetch;

		let touchstartY = 0;

		function isNavOrDescendant(el: EventTarget | null) {
			const nav = document.querySelector('nav'); // change selector if needed
			return el instanceof Node && nav?.contains(el);
		}

		const touchstartHandler = (e: TouchEvent) => {
			if (!isNavOrDescendant(e.target)) return;
			touchstartY = e.touches[0].clientY;
		};

		const touchmoveHandler = (e: TouchEvent) => {
			if (!isNavOrDescendant(e.target)) return;
			const touchY = e.touches[0].clientY;
			const touchDiff = touchY - touchstartY;
			if (touchDiff > 50 && window.scrollY === 0) {
				showRefresh = true;
				e.preventDefault();
			}
		};

		const touchendHandler = (e: TouchEvent) => {
			if (!isNavOrDescendant(e.target)) return;
			if (showRefresh) {
				showRefresh = false;
				location.reload();
			}
		};

		document.addEventListener('touchstart', touchstartHandler);
		document.addEventListener('touchmove', touchmoveHandler, { passive: false });
		document.addEventListener('touchend', touchendHandler);

		if (typeof window !== 'undefined') {
			if (window.applyTheme) {
				window.applyTheme();
			}
		}

		// Listen for messages on the BroadcastChannel
		bc.onmessage = (event) => {
			if (event.data === 'active') {
				isLastActiveTab.set(false); // Another tab became active
			}
		};

		// Set yourself as the last active tab when this tab is focused
		const handlePageHidden = () => {
			pageIsVisible = false;
			pageWasHidden = true;
			clearDisconnectToastTimer();
		};

		const handlePageVisible = () => {
			pageIsVisible = true;
			lastVisibleAt = Date.now();

			isLastActiveTab.set(true); // This tab is now the active tab
			bc.postMessage('active'); // Notify other tabs that this tab is active

			// Check token expiry when the tab becomes active
			checkTokenExpiry();

			if ($socket && !$socket.connected) {
				scheduleDisconnectToast();
			}
		};

		const handleVisibilityChange = () => {
			if (document.visibilityState === 'visible') {
				handlePageVisible();
			} else {
				handlePageHidden();
			}
		};

		// Add event listener for visibility state changes
		document.addEventListener('visibilitychange', handleVisibilityChange);
		window.addEventListener('pagehide', handlePageHidden);
		window.addEventListener('pageshow', handlePageVisible);

		// Call visibility change handler initially to set state on load
		handleVisibilityChange();

		theme.set(localStorage.theme);

		mobile.set(window.innerWidth < BREAKPOINT);

		const onResize = () => {
			if (window.innerWidth < BREAKPOINT) {
				mobile.set(true);
			} else {
				mobile.set(false);
			}
		};
		window.addEventListener('resize', onResize);

		const unsubscribe = user.subscribe((value) => {
			if (tokenTimer) {
				clearInterval(tokenTimer);
				tokenTimer = null;
			}
			if (value) {
				$socket?.off('events', chatEventHandler);
				$socket?.off('events:channel', channelEventHandler);

				$socket?.on('events', chatEventHandler);
				$socket?.on('events:channel', channelEventHandler);

				// Set up the token expiry check
				tokenTimer = setInterval(checkTokenExpiry, 15000);
			} else {
				$socket?.off('events', chatEventHandler);
				$socket?.off('events:channel', channelEventHandler);
			}
		});

		const initialize = async () => {
			let backendConfig = null;
			try {
				backendConfig = await getBackendConfig();
			} catch (error) {
				if (error && typeof error === 'object' && 'authRedirect' in error && error.authRedirect) {
					// Forward-auth proxy is redirecting to an external login page.
					// Full-page navigation lets the browser follow the redirect natively.
					window.location.href = '/';
					return;
				}
				console.error('Error loading backend config:', error);
			}
			// Initialize i18n even if we didn't get a backend config,
			// so `/error` can show something that's not `undefined`.

			if (disposed) return;
			initI18n(localStorage?.locale);
			if (!localStorage.locale) {
				const languages = await getLanguages();
				const browserLanguages = navigator.languages ? navigator.languages : [navigator.language];
				const lang = backendConfig?.default_locale
					? backendConfig.default_locale
					: bestMatchingLanguage(languages, browserLanguages, 'en-US');
				changeLanguage(lang);
				dayjs.locale(lang);
			}

			if (disposed) return;
			if (backendConfig) {
				// Save Backend Status to Store
				await config.set(backendConfig);
				// LICENSE covers this Open WebUI branding surface, including name, logo,
				// visual, textual, symbolic identifiers, metadata, and surrounding UI.
				// Do not alter, remove, obscure, or replace it except as LICENSE permits:
				// https://docs.openwebui.com/license.
				await WEBUI_NAME.set(backendConfig.name);

				if ($config) {
					await setupSocket($config.features?.enable_websocket ?? true);

					if (localStorage.token) {
						// Get Session User Info
						const sessionUser = await getSessionUser(localStorage.token).catch((error) => {
							toast.error(`${error}`);
							return null;
						});

						if (disposed) return;
						if (sessionUser) {
							await user.set(sessionUser);
							if (['user', 'admin'].includes(sessionUser.role)) $socket?.connect();
							try {
								await config.set(await getBackendConfig());
							} catch (error) {
								console.error('Error refreshing backend config:', error);
							}

							// Keep user timezone in sync on every app load/refresh
							const timezone = getUserTimezone();
							if (timezone) {
								updateUserTimezone(localStorage.token, timezone);
							}
						} else {
							setBrowserLogin(null);
							await user.set(undefined);
						}
					}
				}
			} else {
				// Redirect to /error when Backend Not Detected
				await goto(`/error`);
			}

			await tick();
			if (disposed) return;

			if (
				document.documentElement.classList.contains('her') &&
				document.getElementById('progress-bar')
			) {
				stopProgress = loadingProgress.subscribe((value) => {
					const progressBar = document.getElementById('progress-bar');

					if (progressBar) {
						progressBar.style.width = `${value}%`;
					}
				});

				await loadingProgress.set(100);
				if (disposed) return;

				document.getElementById('splash-screen')?.remove();

				const audio = new Audio(`/audio/greeting.mp3`);
				playGreeting = () => void audio.play().catch(() => {});
				document.addEventListener('click', playGreeting, { once: true });

				loaded = true;
			} else {
				document.getElementById('splash-screen')?.remove();
				loaded = true;
			}
		};
		void initialize().catch(() => {
			if (!disposed) void goto('/error');
		});

		return () => {
			disposed = true;
			unsubscribe();
			stopProgress?.();
			if (playGreeting) document.removeEventListener('click', playGreeting);
			if (tokenTimer) clearInterval(tokenTimer);
			if (heartbeatInterval) clearInterval(heartbeatInterval);
			clearDisconnectToastTimer();
			$socket?.removeAllListeners();
			$socket?.disconnect();
			if (window.fetch === localFetch) window.fetch = previousFetch;
			window.removeEventListener('resize', onResize);
			document.removeEventListener('touchstart', touchstartHandler);
			document.removeEventListener('touchmove', touchmoveHandler);
			document.removeEventListener('touchend', touchendHandler);
			document.removeEventListener('visibilitychange', handleVisibilityChange);
			window.removeEventListener('pagehide', handlePageHidden);
			window.removeEventListener('pageshow', handlePageVisible);
			window.removeEventListener('storage', checkTabSession);
			window.removeEventListener('pageshow', checkTabSession);
		};
	});

	$: if (typeof document !== 'undefined') {
		document.documentElement.classList.toggle(
			'high-contrast',
			$settings?.highContrastMode ?? false
		);
	}

	onDestroy(() => {
		bc.close();
	});
</script>

<svelte:head>
	<!-- LICENSE covers this Open WebUI branding surface, including name, logo,
	visual, textual, symbolic identifiers, metadata, and surrounding UI.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
	<title>{$WEBUI_NAME}</title>
	<link crossorigin="anonymous" rel="icon" href="{WEBUI_BASE_URL}/static/favicon.png" />

	<meta name="apple-mobile-web-app-title" content={$WEBUI_NAME} />
	<meta name="description" content={$WEBUI_NAME} />
	<link
		rel="search"
		type="application/opensearchdescription+xml"
		title={$WEBUI_NAME}
		href="/opensearch.xml"
		crossorigin="use-credentials"
	/>
</svelte:head>

<a
	href="#main-content"
	class="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-[9999] focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-gray-900 focus:shadow-lg dark:focus:bg-gray-800 dark:focus:text-gray-100"
>
	{$i18n.t('Skip to main content')}
</a>

{#if showRefresh}
	<div class=" py-5">
		<Spinner className="size-5" />
	</div>
{/if}

{#if loaded}
	{#if $isApp}
		<div class="flex flex-row h-screen">
			<AppSidebar />

			<div class="w-full flex-1 max-w-[calc(100%-4.5rem)]">
				<slot />
			</div>
		</div>
	{:else}
		<slot />
	{/if}
{/if}

<Toaster
	theme={$theme.includes('dark')
		? 'dark'
		: $theme === 'system'
			? window.matchMedia('(prefers-color-scheme: dark)').matches
				? 'dark'
				: 'light'
			: 'light'}
	richColors
	position="top-right"
	closeButton
	toastOptions={{
		classes: {
			closeButton:
				'!bg-white/80 !text-gray-500 !border-gray-200 hover:!bg-gray-50 hover:!text-gray-700 dark:!bg-gray-850 dark:!text-gray-400 dark:!border-gray-700 dark:hover:!bg-gray-800 dark:hover:!text-gray-200'
		}
	}}
/>
