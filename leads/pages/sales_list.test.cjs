const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const template = fs.readFileSync(
    path.join(__dirname, 'templates/pages/salesmanagement/sales/sales_list.html'),
    'utf8',
);

const match = template.match(
    /function isValidClientName\(value\)\s*\{[^}]*\}/,
);

assert.ok(match, 'A função isValidClientName deve existir no template.');

const context = vm.createContext({});
vm.runInContext(match[0], context, { timeout: 1000 });
const isValidClientName = context.isValidClientName;

const acceptedNames = [
    'D - 25 Marcelo',
    ' D 25 - Marcelo',
    'L 24 - Alex Sandro',
    'Alex Sandro (Cliente) / Lote #24',
    'Alex @Campanha 24 [Retorno]',
    'Alex D’Ávila – indicação',
    'Alex Sandro',
    '  L 24 - Alex Sandro  ',
    'A',
    'A'.repeat(255),
    '\u{10400}'.repeat(255),
];

for (const [index, name] of acceptedNames.entries()) {
    test(`aceita nome operacional ${index + 1}`, () => {
        assert.equal(isValidClientName(name), true);
    });
}

const rejectedNames = [
    null,
    undefined,
    '',
    ' \t\u00a0 ',
    'A'.repeat(256),
    '\u{10400}'.repeat(256),
];

for (const [index, name] of rejectedNames.entries()) {
    test(`rejeita nome vazio ou acima do limite ${index + 1}`, () => {
        assert.equal(isValidClientName(name), false);
    });
}

const payerSaleIdUpdate = template.match(
    /var payerSaleId = document\.getElementById\('payerSaleId'\);\s*if \(payerSaleId\) \{\s*payerSaleId\.textContent = 'ID da venda: ' \+ \(vendaId \|\| '[^']+'\);\s*\}/,
);

assert.ok(
    payerSaleIdUpdate,
    'A atualização do ID da venda deve tolerar o elemento ausente para usuários sem permissão de aprovação.',
);

test('tolera a ausência do card exclusivo de aprovação', () => {
    const documentWithoutPayerCard = {
        getElementById() {
            return null;
        },
    };

    assert.doesNotThrow(() => {
        vm.runInNewContext(payerSaleIdUpdate[0], {
            document: documentWithoutPayerCard,
            vendaId: '123',
        });
    });
});

test('preenche o ID da venda quando o card de pagamento existe', () => {
    const payerSaleId = { textContent: '' };
    const documentWithPayerCard = {
        getElementById() {
            return payerSaleId;
        },
    };

    vm.runInNewContext(payerSaleIdUpdate[0], {
        document: documentWithPayerCard,
        vendaId: '123',
    });

    assert.equal(payerSaleId.textContent, 'ID da venda: 123');
});
