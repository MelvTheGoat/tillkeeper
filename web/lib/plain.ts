/**
 * The website can also be built as plain files, for a host that runs no code of ours. Then this is
 * the folder of the address in which they live, such as `/tillkeeper`. It is empty for the whole
 * website, which has a server.
 */
export const BASE = process.env.NEXT_PUBLIC_PLAIN_FILES_IN ?? "";

/** Do we have a server? Without one there are no owners, no demo agents and no reports. */
export const HAS_SERVER = BASE === "";
