# Questions for Bookvault

Subject: API v4, transient orders: cover stock, printing inside the cover, testing

Hello,

We are connecting our website, Unique Magazine, to your API (version 4). We will send single copies to customers in the United Kingdom, as transient orders without a catalogue title or an ISBN. We have read the documentation and could not find answers to the questions below. We will not place live orders until they are clear.

The two products are A4 portrait, 210 × 297 mm, full colour, with a 250 gsm gloss laminated cover:

| | Binding | Inside paper | Inside pages |
|---|---|---|---|
| Standard | Saddle stitch | 115 gsm coated | 8, 12, 16, 20 or 24 |
| Premium | Perfect bound | 150 gsm coated | 36, 44 or 60 |

1. **Cover stock.** `POST /v4/order/transientsku` and the transient order line have no field for the cover stock. Will these orders always be printed on the 250 gsm board? If not, how do we ask for it?
2. **Printing inside the cover.** All our covers are printed on both sides. We send a cover PDF with two pages: first the outside (back, spine, front), then the inside. Is that all you need, or is there a setting? Does it cost extra, and does `title/calculate` include it?
3. **Glue area.** For perfect binding we leave 5 mm without ink beside the spine on both inside faces of the cover, and the inside of the spine. Is this enough?
4. **Minimum pages.** Are all eight combinations above available in the UK with these papers? Is 36 inside pages enough for perfect binding?
5. **Press.** Are these products printed with inkjet or toner? Can a transient order choose, or do you decide?
6. **Testing.** Is there a test environment, or an account in which `POST /v4/order` prints and charges nothing? If not, how do you advise us to test?
7. **Prices.** How long can we rely on a price from `title/calculate` and `dispatch`? Do these amounts include VAT?
8. **Files.** For how long after the order do you download the files from our links? Do you need HTTP range requests or fixed IP addresses?
9. **Royal Mail.** We ask for one service by its ID (`requestedService: Specified`). Can you change it to another carrier without asking us? Do the prices hold for Northern Ireland, the Highlands and the Scottish islands?
10. **Repeated orders.** If we send the same `docRef` twice, do you refuse the second order or print both?
11. **Proofs.** We would like printed proofs of Standard with 24 inside pages and of Premium with 36 and 60. What is the best way to order them?

Thank you.
