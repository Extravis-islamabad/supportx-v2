/**
 * What a `save` rejects with when it handed the change to a dialog instead (a hand-over that
 * asks first): the editor closes quietly, with no "Saved" and no error (lane B's #942 review).
 */
export class HandedOff extends Error {
  constructor() {
    super('handed_off');
    this.name = 'HandedOff';
  }
}
