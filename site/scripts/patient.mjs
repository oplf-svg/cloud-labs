// bootstrap/scripts/patient.py for the importers, which Python's cannot serve: asks again, after a wait, when the answer was
// something that passes by itself (429, 500, 502, 503, 504, or nothing at all). Anything else is given back at the first try, a
// refusal above all, and a lasting error comes back as it was. All questions of one process together wait at most about a minute.
// Where an answer says how long to wait (Retry-After), that is waited, and if it does not fit, the answer comes back at once.
// Only for what may be asked twice: never for a request that changes something.
export const PASSING = [429, 500, 502, 503, 504];
const WAITS = [5, 15, 30];
export const MOST = 60;

const block = (seconds) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, seconds * 1000);
const rest = (seconds) => new Promise((resolve) => setTimeout(resolve, seconds * 1000));

/** What a Retry-After header asks for, in seconds: a number or a date. */
function seconds(said) {
  if (!said) return null;
  if (/^\s*\d+\s*$/.test(said)) return Number(said);
  const until = Date.parse(said);
  return Number.isNaN(until) ? null : Math.max(0, (until - Date.now()) / 1000);
}

export class Patience {
  /** `block` waits for a question that is asked in one go, `rest` for one that is awaited. Seconds, and tests have their own. */
  constructor({ block: sync = block, rest: later = rest, clock = () => performance.now() / 1000 } = {}) {
    Object.assign(this, { block: sync, rest: later, clock, spent: 0 });
  }

  /** How long to wait before the next try, or null if there is to be none. What the failed try took counts too. */
  next(waits, began, after = null) {
    this.spent += this.clock() - began;
    const planned = waits.shift();
    const wait = planned === undefined ? planned : (after ?? planned);
    if (wait === undefined || this.spent + wait > MOST) return null;
    this.spent += wait;
    return wait;
  }

  /** ask() is the question. `passes` says of an error whether it passes by itself. */
  sync(ask, passes) {
    for (const waits = [...WAITS]; ; ) {
      const began = this.clock();
      try {
        return ask();
      } catch (problem) {
        const wait = passes(problem) ? this.next(waits, began) : null;
        if (wait === null) throw problem;
        this.block(wait);
      }
    }
  }

  /** The same for a question that is awaited. `status` gives the HTTP status of an answer, where an answer can be an error. */
  async later(ask, passes, status = () => undefined, after = () => null) {
    for (const waits = [...WAITS]; ; ) {
      const began = this.clock();
      let answer;
      try {
        answer = await ask();
      } catch (problem) {
        const wait = passes(problem) ? this.next(waits, began) : null;
        if (wait === null) throw problem;
        await this.rest(wait);
        continue;
      }
      const wait = PASSING.includes(status(answer)) ? this.next(waits, began, seconds(after(answer))) : null;
      if (wait === null) return answer;
      await this.rest(wait);
    }
  }
}

/** The one of this process. */
export const patience = new Patience();
