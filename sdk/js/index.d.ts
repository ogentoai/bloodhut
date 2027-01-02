/// <reference lib="esnext.disposable" />

/** Where Bloodhut is. Without these: BLOODHUT_URL and BLOODHUT_KEY, then what `bloodhut login` wrote down, then http://localhost:7474. */
export interface Where {
  url?: string;
  /** Not needed on your own Mac. */
  key?: string;
  fetch?: typeof fetch;
}

/** Text or bytes. */
export type Data = string | Uint8Array | ArrayBuffer | Blob;

/** What a hut may reach: everything, nothing, or only these sites and addresses. */
export type Internet = boolean | string[];

export interface NewHut {
  /** What it begins from. Without one it is Debian with Python, Node, git and gcc. Only on a server. */
  template?: string;
  /** Only on a server, like everything here with a size. */
  name?: string;
  cpu?: number;
  /** In GB. */
  memory?: number;
  /** In GB. */
  disk?: number;
  env?: Record<string, string>;
  /** Files to begin with. A path without a slash in front lies in the hut's own folder. */
  files?: Record<string, Data>;
  internet?: Internet;
  /** Ports that get an address on the internet at once. */
  ports?: number[];
  /** After so many seconds without anybody it falls asleep, with its memory. 0 is never. 900 if you leave it out. */
  sleepAfter?: number;
  /** After so many seconds of sleep it goes for good. 0 is never. */
  deleteAfter?: number;
  /** A first command. What it said is in `first`. */
  cmd?: string;
  /** For that command, in milliseconds. */
  timeout?: number;
  signal?: AbortSignal;
}

export interface RunOptions {
  /** Where this one command begins. Otherwise it is where the last one ended. */
  cwd?: string;
  env?: Record<string, string>;
  stdin?: Data;
  /** Only on a server. */
  user?: string;
  /** In milliseconds. After that the command ends with 124. */
  timeout?: number;
  /** What it says, as it says it. If you give back a promise, the command waits for it. */
  onOut?: (text: string) => unknown;
  onErr?: (text: string) => unknown;
  /** False if what it says should only go to onOut and onErr, and not into the result: for what would be too much. */
  keep?: boolean;
  /** Throws if it ends with anything but 0. */
  check?: boolean;
  /** Stops waiting, and ends the command. On a Mac the command goes on in the hut. */
  signal?: AbortSignal;
}

export interface Result {
  code: number;
  out: string;
  err: string;
  /** The folder where the next command begins. */
  cwd: string;
  ms: number;
  timedOut: boolean;
  /** It said so much that not all of it is here. */
  cut: boolean;
  /** It didn't need real Linux. Only on a Mac. */
  simulated?: true;
}

export interface FileInfo {
  name: string;
  kind: "file" | "folder" | "link" | "other";
  size: number;
  mode: string;
  /** Milliseconds since 1970. */
  changed: number;
}

export interface Template {
  name: string;
  description: string | null;
  /** False for those that come with the server. */
  yours: boolean;
  version?: number;
  created?: number;
  memory?: boolean;
}

/** Something that runs by itself in a hut. */
export interface Background {
  pid: number;
  /** The file with what it says. */
  log: string;
  output(): Promise<string>;
  running(): Promise<boolean>;
  /** Ends it, with everything that it started. */
  stop(): Promise<void>;
}

export declare class Bloodhut {
  constructor(where?: Where);
  create(options?: NewHut): Promise<Hut>;
  get(id: string): Promise<Hut>;
  list(): Promise<Hut[]>;
  /** What huts can begin from. Only on a server, like the next two. */
  templates(): Promise<Template[]>;
  addTemplate(name: string, from: ({ image: string } | { folder: string } | { tar: Uint8Array }) & { description?: string; onLog?: (text: string) => unknown; signal?: AbortSignal }): Promise<Template>;
  deleteTemplate(name: string): Promise<void>;
  where(): Promise<{ url: string; key?: string }>;
  /** One request of your own. Throws a BloodhutError if the answer is no. */
  ask(method: string, path: string, options?: { body?: unknown; headers?: Record<string, string>; signal?: AbortSignal }): Promise<Response>;
  json(method: string, path: string, options?: { body?: unknown; headers?: Record<string, string>; signal?: AbortSignal }): Promise<any>;
}

export declare class Hut {
  private constructor();
  readonly id: string;
  readonly name: string | null;
  /** "simulated" is only on a Mac. */
  readonly lives: "simulated" | "linux" | "asleep" | "starting" | "stopped" | "broken" | "going";
  /** Where the next command begins. */
  readonly cwd: string;
  /** The hut's own folder. A path without a slash in front lies below it, wherever the last command ended. */
  readonly folder: string;
  readonly user?: string;
  readonly template?: string;
  readonly cpu?: number;
  readonly memory?: number;
  readonly disk?: number;
  readonly internet?: Internet;
  readonly ports?: { port: number; url: string }[];
  readonly sleepAfter?: number;
  readonly deleteAfter?: number;
  readonly created?: number;
  readonly trouble?: string;
  /** What the first command said, if it was made with one. */
  readonly first?: Result;

  run(cmd: string, options?: RunOptions): Promise<Result>;
  start(cmd: string, options?: Pick<RunOptions, "cwd" | "env" | "user">): Promise<Background>;

  read(path: string): Promise<string>;
  readBytes(path: string): Promise<Uint8Array>;
  write(path: string, data: Data, options?: { mode?: number | string }): Promise<void>;
  files(path?: string): Promise<FileInfo[]>;
  /** A file, or a folder with everything in it. */
  remove(path: string): Promise<void>;
  /** A file or a folder of this computer, under that name in the hut. Needs Node or Bun, like the next one. */
  upload(here: string, there: string): Promise<void>;
  /** And the other way around. */
  download(there: string, here: string): Promise<void>;

  /** Gives a port an address on the internet, for everybody who knows it. Only on a server. */
  open(port: number): Promise<string>;
  close(port: number): Promise<void>;

  /** A copy of it as it is now, with its memory and the programs that run in it. The name stays with this one. */
  fork(options?: { name?: string }): Promise<Hut>;
  fork(count: number): Promise<Hut[]>;
  sleep(): Promise<this>;
  wake(): Promise<this>;
  restart(): Promise<this>;
  refresh(): Promise<this>;
  update(changes: Pick<NewHut, "name" | "internet" | "sleepAfter" | "deleteAfter"> & { env?: Record<string, string | null> }): Promise<this>;
  save(name: string, options?: { description?: string; memory?: boolean }): Promise<Template>;
  logs(lines?: number): Promise<string>;
  delete(): Promise<void>;
  [Symbol.asyncDispose](): Promise<void>;
}

export declare class BloodhutError extends Error {
  /** That of HTTP, or 0. */
  status: number;
  /** A word for programs, like "no_such_hut". */
  code: string;
  /** What a command said that failed, with `check`. */
  result?: Result;
}

export default Bloodhut;
