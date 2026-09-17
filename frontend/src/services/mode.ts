// `npm run dev:live` is an explicit opt-in; existing demo mode is unchanged.
export const isMock = import.meta.env.MODE !== 'live' && import.meta.env.VITE_API_MODE !== 'http'
