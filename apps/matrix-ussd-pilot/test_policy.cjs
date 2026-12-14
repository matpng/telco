const assert=require('node:assert/strict'),p=require('./assets/policy.js');
assert.equal(p.clean('１２３４ ５６７８ ９０１２３'),'1234567890123');
assert.equal(p.valid('1234567890123','digicel'),true);assert.equal(p.valid('123456789012','digicel'),false);
assert.equal(p.valid('123456789012345','vodafone'),true);assert.equal(p.valid('1234567890123456','vodafone'),false);
assert.deepEqual(p.candidates('Digicel\nSerial number\n9999999999999\nPIN\n1234 5678 90123','digicel'),['1234567890123']);
assert.deepEqual(p.candidates('PIN 1234567890123\nPIN 9876543210987','digicel'),['1234567890123','9876543210987']);
assert.deepEqual(p.candidates('PIN 12345678\n90123','digicel'),[]);
assert.deepEqual(p.candidates('Call *121*1234567890123#','digicel'),[]);
assert.throws(()=>p.candidates('Vodafone PIN 123456789012345','digicel'));
assert.equal(p.command('1234567890123','digicel'),'*121*1234567890123#');
console.log('PASS: web voucher length, Unicode digits, serial exclusion, ambiguity and row boundaries');

assert.equal(p.enquiry('digicel','airtime').command,'*120#');
assert.equal(p.enquiry('digicel','bundles').command,'*130#');
assert.equal(p.enquiry('vodafone','number').command,'*100#');
assert.equal(p.enquiry('telikom','airtime').command,'*120#');
assert.equal(p.enquiry('telikom','bundles'),null);
assert.equal(p.enquiry('constructor','airtime'),null);
console.log('PASS: carrier-specific enquiry catalogue and unsupported actions');
